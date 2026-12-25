"""Document audit, synthetic demo pack, and session lifecycle endpoints."""

import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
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
    delete_audit_session,
    get_audit_session,
    run_document_audit,
)
from backend.schemas.audit import AuditSessionResponse
from backend.schemas.extraction import ExtractedDocument
from backend.schemas.telemetry import AdapterUsageRecord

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
    session, telemetry, extracted_preview = await run_document_audit(
        derivative_bytes=redacted.derivative_bytes,
        mime_type=redacted.mime_type,
        doc_type=doc_type,
        page_count=redacted.page_count,
        language=language,
        redaction_check_status=redacted.redaction_check_status,
        adapter=adapter,
        settings=settings,
    )
    return AuditEnvelopeResponse(
        session=session,
        telemetry=telemetry,
        redaction_note=redacted.redaction_note,
        extracted_preview=extracted_preview,
    )


@router.post("/audit/demo/{pack_id}", response_model=AuditEnvelopeResponse)
async def audit_synthetic_demo_pack(
    pack_id: Literal["bank_statement_synthetic", "pharmacy_bill_synthetic", "kirana_bill_synthetic"] | str,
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
    extracted = ExtractedDocument.model_validate_json(pack_path.read_text(encoding="utf-8"))
    settings = get_settings()
    session = await build_and_store_audit_from_extracted(
        extracted=extracted,
        telemetry_records=[],
        redaction_check_status="passed_automated_check",
        is_synthetic_demo=True,
        settings=settings,
    )
    return AuditEnvelopeResponse(
        session=session,
        telemetry=[],
        redaction_note=DEMO_PACK_NOTES[pack_id],
        extracted_preview=build_extracted_preview(extracted),
    )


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
