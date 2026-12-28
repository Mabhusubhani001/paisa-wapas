"""Document audit, synthetic demo pack, and session lifecycle endpoints."""

import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel

from backend.api.rate_limit import get_client_ip
from backend.config import get_settings
from backend.privacy import (
    redact_derivative_document,
    require_external_processing_consent,
)
from backend.sarvam.adapters.protocols import UploadDocTypeLiteral
from backend.sarvam.gateway import (
    build_and_store_audit_from_extracted,
    build_extracted_preview,
    confirm_finding_draft,
    delete_audit_session,
    generate_session_audio_brief,
    get_audit_session,
    get_recent_telemetry,
    get_session_telemetry,
    run_document_audit,
)
from backend.schemas.audit import AuditFinding, AuditSessionResponse
from backend.schemas.extraction import ExtractedDocument
from backend.schemas.telemetry import AdapterUsageRecord, TelemetrySummaryResponse
from backend.schemas.voice import AudioBriefResponse

router = APIRouter(prefix="/api", tags=["audit"])

DEMO_PACKS_DIR = Path(__file__).resolve().parent.parent / "data" / "demo_packs"
SUPPORTED_DEMO_PACKS = frozenset(
    {"bank_statement_synthetic", "pharmacy_bill_synthetic", "kirana_bill_synthetic"}
)
DEMO_PACK_NOTES = {
    "bank_statement_synthetic": "100% synthetic Indian bank statement demo pack (contains zero real PII).",
    "pharmacy_bill_synthetic": "100% synthetic Indian pharmacy bill demo pack (contains zero real PII).",
    "kirana_bill_synthetic": "100% synthetic Indian kirana bill demo pack (contains zero real PII).",
}


class ConfirmDraftRequest(BaseModel):
    """Human-in-the-loop request to generate an editable guidance draft."""

    language: str = "en-IN"


class ConfirmDraftResponse(BaseModel):
    """Updated finding and 105B telemetry returned after human confirmation."""

    finding: AuditFinding
    telemetry: AdapterUsageRecord


class AuditEnvelopeResponse(BaseModel):
    """Combined audit session and adapter telemetry payload."""

    session: AuditSessionResponse
    telemetry: list[AdapterUsageRecord]
    redaction_note: str
    extracted_preview: list[str] = []


@router.post("/audit/document", response_model=AuditEnvelopeResponse)
async def audit_uploaded_document(
    request: Request,
    file: UploadFile = File(...),
    doc_type: UploadDocTypeLiteral = Form("auto"),
    consent_acknowledged: bool = Form(False),
    redact_pii: bool = Form(True),
    language: str = Form("en-IN"),
) -> AuditEnvelopeResponse:
    """Validate consent & upload, redact derivative, extract via Document AI, and run engine."""
    settings = get_settings()
    rate_limiter = request.app.state.rate_limiter
    await rate_limiter.check(get_client_ip(request))

    require_external_processing_consent(consent_acknowledged, is_synthetic_demo=False)

    raw_bytes = await file.read(settings.max_upload_bytes + 1)
    redacted = redact_derivative_document(
        raw_bytes,
        max_upload_bytes=settings.max_upload_bytes,
        max_pdf_pages=settings.max_pdf_pages,
        redact_pii=redact_pii,
        declared_mime=file.content_type,
    )

    adapter = request.app.state.doc_ai_adapter
    prism_adapter = getattr(request.app.state, "prism_adapter", None)
    llm_adapter = getattr(request.app.state, "llm_adapter", None)
    session, telemetry, extracted_preview = await run_document_audit(
        derivative_bytes=redacted.derivative_bytes,
        mime_type=redacted.mime_type,
        doc_type=doc_type,
        page_count=redacted.page_count,
        language=language,
        redaction_check_status=redacted.redaction_check_status,
        adapter=adapter,
        settings=settings,
        prism_adapter=prism_adapter,
        llm_adapter=llm_adapter,
    )
    return AuditEnvelopeResponse(
        session=session,
        telemetry=telemetry,
        redaction_note=redacted.redaction_note,
        extracted_preview=extracted_preview,
    )


@router.post("/audit/demo/{pack_id}", response_model=AuditEnvelopeResponse)
async def audit_synthetic_demo_pack(
    request: Request,
    pack_id: Literal["bank_statement_synthetic", "pharmacy_bill_synthetic", "kirana_bill_synthetic"] | str,
    include_ai: bool = Query(False),
    language: str = Query("en-IN"),
) -> AuditEnvelopeResponse:
    """Run deterministic financial engine over a checked-in 100% synthetic demo pack."""
    if pack_id not in SUPPORTED_DEMO_PACKS:
        raise HTTPException(
            status_code=404,
            detail={
                "error_code": "demo_pack_not_found",
                "message": f"Unknown demo pack '{pack_id}'.",
            },
        )
    pack_path = DEMO_PACKS_DIR / f"{pack_id}.json"
    if not pack_path.exists():
        raise HTTPException(
            status_code=404,
            detail={
                "error_code": "demo_pack_missing",
                "message": "Synthetic demo pack asset is missing.",
            },
        )
    settings = get_settings()
    prism_adapter = None
    llm_adapter = None
    if include_ai:
        await request.app.state.rate_limiter.check(get_client_ip(request))
        prism_adapter = getattr(request.app.state, "prism_adapter", None)
        llm_adapter = getattr(request.app.state, "llm_adapter", None)

    extracted = ExtractedDocument.model_validate_json(pack_path.read_text(encoding="utf-8"))
    session = await build_and_store_audit_from_extracted(
        extracted=extracted,
        telemetry_records=[],
        redaction_check_status="passed_automated_check",
        is_synthetic_demo=True,
        settings=settings,
        prism_adapter=prism_adapter,
        llm_adapter=llm_adapter,
        language=language,
    )
    telemetry = (
        await get_session_telemetry(settings.database_path, session.session_id)
        if include_ai
        else []
    )
    return AuditEnvelopeResponse(
        session=session,
        telemetry=telemetry,
        redaction_note=DEMO_PACK_NOTES[pack_id],
        extracted_preview=build_extracted_preview(extracted),
    )


@router.post(
    "/sessions/{session_id}/findings/{finding_id}/confirm-draft",
    response_model=ConfirmDraftResponse,
)
async def confirm_and_generate_draft(
    request: Request,
    session_id: str,
    finding_id: str,
    payload: ConfirmDraftRequest | None = None,
) -> ConfirmDraftResponse:
    """Human-in-the-loop confirmation to generate an editable 105B draft for one finding."""
    await request.app.state.rate_limiter.check(get_client_ip(request))
    settings = get_settings()
    llm_adapter = getattr(request.app.state, "llm_adapter", None)
    if llm_adapter is None:
        raise HTTPException(
            status_code=503,
            detail={
                "error_code": "llm_unavailable",
                "message": "Guidance assistant is currently unavailable.",
            },
        )
    lang = payload.language if payload else "en-IN"
    result = await confirm_finding_draft(
        db_path=settings.database_path,
        session_id=session_id,
        finding_id=finding_id,
        llm_adapter=llm_adapter,
        language=lang,
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error_code": "finding_not_found",
                "message": "Session or finding not found or expired.",
            },
        )
    updated_finding, usage = result
    return ConfirmDraftResponse(finding=updated_finding, telemetry=usage)


@router.get("/sessions/{session_id}", response_model=AuditSessionResponse)
async def read_session(session_id: str) -> AuditSessionResponse:
    """Reload a non-expired sanitized audit session."""
    settings = get_settings()
    session = await get_audit_session(settings.database_path, session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error_code": "session_not_found",
                "message": "Session not found or expired.",
            },
        )
    return session


@router.get("/telemetry", response_model=TelemetrySummaryResponse)
async def read_telemetry(limit: int = Query(30, ge=1, le=100)) -> TelemetrySummaryResponse:
    """Return aggregated Sarvam AI telemetry and recent non-PII adapter logs."""
    settings = get_settings()
    return await get_recent_telemetry(settings.database_path, limit=limit)


@router.post(
    "/sessions/{session_id}/audio-brief",
    response_model=AudioBriefResponse,
)
async def create_session_audio_brief(
    request: Request,
    session_id: str,
    payload: ConfirmDraftRequest | None = None,
) -> AudioBriefResponse:
    """Generate a vernacular Family Audio Brief for an existing audit session."""
    await request.app.state.rate_limiter.check(get_client_ip(request))
    settings = get_settings()
    lang = payload.language if payload else "enhi"
    brief = await generate_session_audio_brief(
        db_path=settings.database_path,
        session_id=session_id,
        language=lang,
        llm_adapter=getattr(request.app.state, "llm_adapter", None),
        tts_adapter=getattr(request.app.state, "tts_adapter", None),
    )
    if brief is None:
        raise HTTPException(
            status_code=404,
            detail={
                "error_code": "session_not_found",
                "message": "Session not found or expired.",
            },
        )
    return brief


@router.delete("/sessions/{session_id}")
async def clear_session(session_id: str) -> dict[str, str]:
    """Delete an audit session immediately on user request."""
    settings = get_settings()
    deleted = await delete_audit_session(settings.database_path, session_id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail={
                "error_code": "session_not_found",
                "message": "Session not found or already deleted.",
            },
        )
    return {"status": "deleted", "session_id": session_id}
