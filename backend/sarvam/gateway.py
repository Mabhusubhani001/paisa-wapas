"""Audit orchestration, telemetry logging, and sanitized SQLite session store."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import uuid

import aiosqlite

from backend.config import Settings
from backend.db.catalog import load_jan_aushadhi_catalog, seed_jan_aushadhi_catalog
from backend.db.sqlite import purge_expired_sessions
from backend.engine.autopay_detector import detect_recurring_debits
from backend.engine.bill_auditor import audit_bill_arithmetic
from backend.engine.fee_reviewer import review_statement_fees
from backend.engine.money import paise_to_rupees_str, sum_paise
from backend.engine.pharma_matcher import match_pharmacy_medicines
from backend.engine.pre_spend import evaluate_pre_spend_impact
from backend.privacy.redactor import sanitize_text_for_storage
from backend.sarvam.adapters.protocols import (
    DocumentAIProtocol,
    LLMGuidanceProtocol,
    PrismProtocol,
    STTProtocol,
    TTSProtocol,
    UploadDocTypeLiteral,
)
from backend.schemas.audit import (
    AuditFinding,
    AuditSessionResponse,
    AuditSummaryMetrics,
)
from backend.schemas.common import RedactionCheckStatus
from backend.schemas.extraction import ExtractedDocument
from backend.schemas.telemetry import (
    AdapterUsageRecord,
    ProductTelemetryAggregate,
    TelemetryLogEntry,
    TelemetrySummaryResponse,
)
from backend.schemas.voice import AudioBriefResponse, PreSpendResponse


def compute_summary_metrics(findings: list[AuditFinding]) -> AuditSummaryMetrics:
    """Aggregate finding totals separately without mixing monetary types."""
    one_time = sum_paise(
        f.deterministic_calc.one_time_observed_paise or 0 for f in findings
    )
    recurring = sum_paise(
        f.deterministic_calc.recurring_cycle_paise or 0 for f in findings
    )
    annualised = sum_paise(
        f.deterministic_calc.annualised_estimate_paise or 0 for f in findings
    )
    sip_total = sum_paise(
        f.deterministic_calc.illustrative_sip_10yr_paise or 0 for f in findings
    )
    return AuditSummaryMetrics(
        one_time_observed_total_paise=one_time,
        recurring_cycle_total_paise=recurring,
        annualised_estimate_total_paise=annualised,
        illustrative_sip_10yr_total_paise=sip_total,
        finding_count=len(findings),
    )


def build_extracted_preview(extracted: ExtractedDocument, *, limit: int = 25) -> list[str]:
    """Return sanitized extracted row summaries for user verification in UI."""
    preview: list[str] = []
    for row in extracted.transactions[:limit]:
        date_str = row.txn_date.isoformat() if row.txn_date else "undated"
        preview.append(
            sanitize_text_for_storage(
                f"{date_str} · {row.description_redacted} · {row.direction.upper()} {paise_to_rupees_str(row.amount_paise)}"
            )
        )
    for item in extracted.line_items[: max(0, limit - len(preview))]:
        parts = [item.item_name]
        if item.quantity is not None:
            parts.append(f"Qty {item.quantity}")
        if item.mrp_paise is not None:
            parts.append(f"MRP {paise_to_rupees_str(item.mrp_paise)}")
        if item.unit_price_paise is not None:
            parts.append(f"Rate {paise_to_rupees_str(item.unit_price_paise)}")
        if item.line_total_paise is not None:
            parts.append(f"Total {paise_to_rupees_str(item.line_total_paise)}")
        preview.append(sanitize_text_for_storage(" · ".join(parts)))
    return preview


async def persist_audit_session(
    *,
    db_path: str,
    session: AuditSessionResponse,
    telemetry_records: list[AdapterUsageRecord],
) -> None:
    """Purge expired sessions and store sanitized session & telemetry records."""
    await purge_expired_sessions(db_path)
    summary_payload = {
        **session.summary_metrics.model_dump(mode="json"),
        "_is_synthetic_demo": session.is_synthetic_demo,
        "_redaction_check_status": session.redaction_check_status,
    }
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        await db.execute(
            """
            INSERT INTO audit_sessions (
                session_id, doc_type, rule_bundle_version, extraction_status,
                summary_metrics_json, findings_json, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session.session_id,
                session.doc_type,
                session.rule_bundle_version,
                session.extraction_status,
                json.dumps(summary_payload),
                json.dumps([f.model_dump(mode="json") for f in session.findings]),
                session.created_at,
                session.expires_at,
            ),
        )
        for rec in telemetry_records:
            await db.execute(
                """
                INSERT INTO telemetry_logs (
                    session_id, sarvam_product, model_name, latency_ms,
                    usage_source, input_units, output_units,
                    estimated_cost_paise, status, error_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.session_id,
                    rec.sarvam_product,
                    rec.model_name,
                    rec.latency_ms,
                    rec.usage_source,
                    rec.input_units,
                    rec.output_units,
                    rec.estimated_cost_paise,
                    rec.status,
                    rec.error_code,
                    session.created_at,
                ),
            )
        await db.commit()


async def enrich_findings_with_ai(
    findings: list[AuditFinding],
    *,
    prism_adapter: PrismProtocol | None,
    llm_adapter: LLMGuidanceProtocol | None,
    language: str = "en-IN",
) -> list[AdapterUsageRecord]:
    """Run Prism triage and auto-generate 105B drafts only for >=0.90 routing bucket."""
    if not findings:
        return []

    telemetry: list[AdapterUsageRecord] = []

    if prism_adapter is not None:
        prism_results = await asyncio.gather(
            *(prism_adapter.triage_finding(f) for f in findings)
        )
        for finding, (triage, usage) in zip(findings, prism_results):
            telemetry.append(usage)
            if triage is not None:
                finding.prism_triage = triage

    if llm_adapter is not None:
        auto_draft_targets = [
            f
            for f in findings
            if f.prism_triage is not None
            and f.prism_triage.routing_bucket == "draft_ready_for_user_approval"
        ]
        if auto_draft_targets:
            llm_results = await asyncio.gather(
                *(
                    llm_adapter.generate_guidance(f, language=language)
                    for f in auto_draft_targets
                )
            )
            for finding, (guidance, usage) in zip(auto_draft_targets, llm_results):
                telemetry.append(usage)
                if guidance is not None:
                    finding.guidance_draft = guidance

    return telemetry


async def build_and_store_audit_from_extracted(
    *,
    extracted: ExtractedDocument,
    telemetry_records: list[AdapterUsageRecord],
    redaction_check_status: RedactionCheckStatus,
    is_synthetic_demo: bool,
    settings: Settings,
    prism_adapter: PrismProtocol | None = None,
    llm_adapter: LLMGuidanceProtocol | None = None,
    language: str = "en-IN",
) -> AuditSessionResponse:
    """Run deterministic audit rules on extracted data, optional AI triage, and persist."""
    findings: list[AuditFinding] = []
    if extracted.doc_type in ("bank_statement", "credit_card_bill"):
        findings.extend(detect_recurring_debits(extracted))
        findings.extend(review_statement_fees(extracted))
    else:
        findings.extend(audit_bill_arithmetic(extracted))
        if extracted.doc_type == "pharmacy_bill":
            await seed_jan_aushadhi_catalog(settings.database_path)
            catalog = await load_jan_aushadhi_catalog(settings.database_path)
            findings.extend(match_pharmacy_medicines(extracted, catalog))

    ai_telemetry = await enrich_findings_with_ai(
        findings,
        prism_adapter=prism_adapter,
        llm_adapter=llm_adapter,
        language=language,
    )
    all_telemetry = [*telemetry_records, *ai_telemetry]

    summary = compute_summary_metrics(findings)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=settings.session_ttl_hours)

    session = AuditSessionResponse(
        session_id=str(uuid.uuid4()),
        doc_type=extracted.doc_type,
        is_synthetic_demo=is_synthetic_demo,
        redaction_check_status=redaction_check_status,
        rule_bundle_version=settings.rule_bundle_version,
        extraction_status=extracted.extraction_status,
        summary_metrics=summary,
        findings=findings,
        created_at=now.isoformat(),
        expires_at=expires.isoformat(),
    )
    await persist_audit_session(
        db_path=settings.database_path,
        session=session,
        telemetry_records=all_telemetry,
    )
    return session


async def run_document_audit(
    *,
    derivative_bytes: bytes,
    mime_type: str,
    doc_type: UploadDocTypeLiteral,
    page_count: int,
    language: str,
    redaction_check_status: RedactionCheckStatus,
    adapter: DocumentAIProtocol,
    settings: Settings,
    prism_adapter: PrismProtocol | None = None,
    llm_adapter: LLMGuidanceProtocol | None = None,
) -> tuple[AuditSessionResponse, list[AdapterUsageRecord], list[str]]:
    """Extract via Document AI, run deterministic rules + Prism/105B, and store session."""
    extracted, doc_usage = await adapter.extract_document(
        derivative_bytes,
        mime_type=mime_type,
        doc_type=doc_type,
        page_count=page_count,
        language=language,
    )
    telemetry: list[AdapterUsageRecord] = [doc_usage]
    session = await build_and_store_audit_from_extracted(
        extracted=extracted,
        telemetry_records=telemetry,
        redaction_check_status=redaction_check_status,
        is_synthetic_demo=False,
        settings=settings,
        prism_adapter=prism_adapter,
        llm_adapter=llm_adapter,
        language=language,
    )
    # Re-read total telemetry emitted for this session so caller receives DocAI + Prism + 105B records.
    all_telemetry = await get_session_telemetry(settings.database_path, session.session_id)
    return session, all_telemetry or telemetry, build_extracted_preview(extracted)


async def get_session_telemetry(db_path: str, session_id: str) -> list[AdapterUsageRecord]:
    """Read telemetry records for a session from SQLite."""
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            """
            SELECT sarvam_product, model_name, latency_ms, usage_source,
                   input_units, output_units, estimated_cost_paise, status, error_code
            FROM telemetry_logs WHERE session_id = ? ORDER BY id ASC
            """,
            (session_id,),
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        AdapterUsageRecord(
            sarvam_product=r[0],
            model_name=r[1],
            latency_ms=int(r[2]),
            usage_source=r[3],
            provider_usage=None,
            input_units=r[4],
            output_units=r[5],
            estimated_cost_paise=r[6],
            pricing_table_version="2026-12-v1",
            status=r[7],
            error_code=r[8],
        )
        for r in rows
    ]


async def confirm_finding_draft(
    *,
    db_path: str,
    session_id: str,
    finding_id: str,
    llm_adapter: LLMGuidanceProtocol,
    language: str = "en-IN",
) -> tuple[AuditFinding, AdapterUsageRecord] | None:
    """Human-in-the-loop confirmation: generate and persist 105B guidance for one finding."""
    session = await get_audit_session(db_path, session_id)
    if session is None:
        return None

    target_idx = next(
        (i for i, f in enumerate(session.findings) if f.finding_id == finding_id),
        None,
    )
    if target_idx is None:
        return None

    target = session.findings[target_idx]
    guidance, usage = await llm_adapter.generate_guidance(target, language=language)
    if guidance is not None:
        target.guidance_draft = guidance
        session.findings[target_idx] = target

    now_iso = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        if guidance is not None:
            await db.execute(
                "UPDATE audit_sessions SET findings_json = ? WHERE session_id = ?",
                (
                    json.dumps([f.model_dump(mode="json") for f in session.findings]),
                    session_id,
                ),
            )
        await db.execute(
            """
            INSERT INTO telemetry_logs (
                session_id, sarvam_product, model_name, latency_ms,
                usage_source, input_units, output_units,
                estimated_cost_paise, status, error_code, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                usage.sarvam_product,
                usage.model_name,
                usage.latency_ms,
                usage.usage_source,
                usage.input_units,
                usage.output_units,
                usage.estimated_cost_paise,
                usage.status,
                usage.error_code,
                now_iso,
            ),
        )
        await db.commit()

    return target, usage


async def get_audit_session(db_path: str, session_id: str) -> AuditSessionResponse | None:
    """Fetch a non-expired sanitized audit session from SQLite."""
    await purge_expired_sessions(db_path)
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            """
            SELECT session_id, doc_type, rule_bundle_version, extraction_status,
                   summary_metrics_json, findings_json, created_at, expires_at
            FROM audit_sessions WHERE session_id = ?
            """,
            (session_id,),
        ) as cursor:
            row = await cursor.fetchone()
    if row is None:
        return None
    summary_raw = json.loads(row[4])
    findings_raw = json.loads(row[5])
    return AuditSessionResponse(
        session_id=row[0],
        doc_type=row[1],
        is_synthetic_demo=bool(summary_raw.get("_is_synthetic_demo", False)),
        redaction_check_status=summary_raw.get("_redaction_check_status", "passed_automated_check"),
        rule_bundle_version=row[2],
        extraction_status=row[3],
        summary_metrics=AuditSummaryMetrics.model_validate(summary_raw),
        findings=[AuditFinding.model_validate(item) for item in findings_raw],
        created_at=row[6],
        expires_at=row[7],
    )


async def delete_audit_session(db_path: str, session_id: str) -> bool:
    """Delete a user session from SQLite immediately."""
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        cursor = await db.execute(
            "DELETE FROM audit_sessions WHERE session_id = ?",
            (session_id,),
        )
        await db.commit()
        return cursor.rowcount > 0


PRE_SPEND_DISCLAIMER = (
    "Voluntary pre-spend reflection only — PaisaWapas does not intercept or block external "
    "UPI, card, or banking apps. Illustrative 10-year projections assume 12.00% p.a. and are not guaranteed."
)


async def _insert_telemetry_records(
    db_path: str,
    session_id: str | None,
    records: list[AdapterUsageRecord],
) -> None:
    if not records:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        for rec in records:
            await db.execute(
                """
                INSERT INTO telemetry_logs (
                    session_id, sarvam_product, model_name, latency_ms,
                    usage_source, input_units, output_units,
                    estimated_cost_paise, status, error_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    rec.sarvam_product,
                    rec.model_name,
                    rec.latency_ms,
                    rec.usage_source,
                    rec.input_units,
                    rec.output_units,
                    rec.estimated_cost_paise,
                    rec.status,
                    rec.error_code,
                    now_iso,
                ),
            )
        await db.commit()


def _build_deterministic_audio_brief_fallback(session: AuditSessionResponse) -> str:
    s = session.summary_metrics
    parts = [
        f"PaisaWapas found {s.finding_count} reviewable item(s) in your {session.doc_type.replace('_', ' ')}."
    ]
    if s.one_time_observed_total_paise > 0:
        parts.append(
            f"Observed one-time bill, fee, or unit-price total is {paise_to_rupees_str(s.one_time_observed_total_paise)}."
        )
    if s.recurring_cycle_total_paise > 0:
        parts.append(
            f"Observed recurring cycle debits total {paise_to_rupees_str(s.recurring_cycle_total_paise)}, "
            f"or {paise_to_rupees_str(s.annualised_estimate_total_paise)} annualised."
        )
    if any(f.category == "pharma_comparison" for f in session.findings):
        parts.append(
            "For medicine price comparisons, always consult your doctor or licensed pharmacist before changing any medicine."
        )
    return " ".join(parts)


async def generate_session_audio_brief(
    *,
    db_path: str,
    session_id: str,
    language: str,
    llm_adapter: LLMGuidanceProtocol | None,
    tts_adapter: TTSProtocol | None,
) -> AudioBriefResponse | None:
    """Generate a vernacular Bulbul audio brief summarizing one audit session."""
    session = await get_audit_session(db_path, session_id)
    if session is None:
        return None

    telemetry: list[AdapterUsageRecord] = []
    fallback_used = False
    brief_text: str | None = None

    if llm_adapter is not None:
        brief_text, llm_usage = await llm_adapter.generate_audio_brief(
            session=session,
            language=language,
        )
        telemetry.append(llm_usage)

    if not brief_text:
        fallback_used = True
        brief_text = _build_deterministic_audio_brief_fallback(session)

    audio_b64: str | None = None
    audio_mime: str | None = None
    if tts_adapter is not None:
        tts_res, tts_usage = await tts_adapter.synthesize_speech(
            brief_text,
            language_code=language,
        )
        telemetry.append(tts_usage)
        if tts_res is not None:
            audio_b64 = tts_res.audio_base64
            audio_mime = tts_res.mime_type
        else:
            fallback_used = True
    else:
        fallback_used = True

    await _insert_telemetry_records(db_path, session_id, telemetry)

    return AudioBriefResponse(
        session_id=session_id,
        language=language,
        brief_text=brief_text,
        audio_base64=audio_b64,
        audio_mime_type=audio_mime,
        fallback_used=fallback_used,
        disclaimer=(
            "Vernacular audio brief for review only — verify figures against your statement or bill. "
            "Medicine comparisons require doctor/pharmacist advice."
        ),
        telemetry=telemetry,
    )


async def get_recent_telemetry(db_path: str, *, limit: int = 30) -> TelemetrySummaryResponse:
    """Read aggregated telemetry metrics and recent non-PII adapter logs."""
    safe_limit = max(1, min(100, limit))
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            """
            SELECT sarvam_product,
                   COUNT(*) AS calls,
                   SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS ok_calls,
                   CAST(ROUND(AVG(latency_ms)) AS INTEGER) AS avg_latency_ms,
                   SUM(COALESCE(estimated_cost_paise, 0)) AS cost_paise
            FROM telemetry_logs
            GROUP BY sarvam_product
            """
        ) as agg_cur:
            agg_rows = await agg_cur.fetchall()

        async with db.execute(
            """
            SELECT id, session_id, sarvam_product, model_name, latency_ms,
                   usage_source, input_units, output_units,
                   estimated_cost_paise, status, error_code, created_at
            FROM telemetry_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ) as log_cur:
            log_rows = await log_cur.fetchall()

    by_product: dict[str, ProductTelemetryAggregate] = {}
    total_calls = 0
    total_cost = 0
    for row in agg_rows:
        calls = int(row[1] or 0)
        ok_calls = int(row[2] or 0)
        avg_lat = int(row[3] or 0)
        cost = int(row[4] or 0)
        by_product[str(row[0])] = ProductTelemetryAggregate(
            calls=calls,
            ok_calls=ok_calls,
            avg_latency_ms=avg_lat,
            estimated_cost_paise=cost,
        )
        total_calls += calls
        total_cost += cost

    recent_logs = [
        TelemetryLogEntry(
            id=int(r[0]),
            session_id=r[1],
            sarvam_product=r[2],
            model_name=r[3],
            latency_ms=int(r[4]),
            usage_source=r[5],
            input_units=r[6],
            output_units=r[7],
            estimated_cost_paise=r[8],
            status=r[9],
            error_code=r[10],
            created_at=r[11],
        )
        for r in log_rows
    ]
    return TelemetrySummaryResponse(
        total_calls=total_calls,
        total_estimated_cost_paise=total_cost,
        by_product=by_product,
        recent_logs=recent_logs,
    )


async def run_pre_spend_pause(
    *,
    audio_bytes: bytes | None,
    audio_filename: str | None,
    audio_mime_type: str | None,
    text_input: str,
    monthly_budget_remaining_paise: int,
    language: str,
    proposed_spend_paise_override: int | None,
    is_recurring_emi_override: bool | None,
    settings: Settings,
    stt_adapter: STTProtocol | None,
    prism_adapter: PrismProtocol | None,
    llm_adapter: LLMGuidanceProtocol | None,
    tts_adapter: TTSProtocol | None,
) -> PreSpendResponse:
    """Execute voice/text Pre-Spend Pause workflow with Zero-LLM-Math and safe fallbacks."""
    import time

    started = time.monotonic()
    telemetry: list[AdapterUsageRecord] = []
    fallback_used = False

    clean_text = sanitize_text_for_storage(text_input or "").strip()
    transcript = clean_text
    detected_language = language

    if audio_bytes:
        if stt_adapter is None:
            fallback_used = True
        else:
            stt_res, stt_usage = await stt_adapter.transcribe_audio(
                audio_bytes,
                filename=audio_filename or "clip.webm",
                mime_type=audio_mime_type or "audio/webm",
                language_code=language,
            )
            telemetry.append(stt_usage)
            if stt_res is not None and stt_res.transcript.strip():
                transcript = sanitize_text_for_storage(stt_res.transcript).strip()
                if language in ("", "auto", "unknown"):
                    detected_language = stt_res.language_code
            else:
                fallback_used = True
                if not transcript:
                    transcript = "Could not transcribe voice clip clearly."

    impact = evaluate_pre_spend_impact(
        transcript,
        monthly_budget_remaining_paise=monthly_budget_remaining_paise,
        proposed_spend_paise_override=proposed_spend_paise_override,
        is_recurring_emi_override=is_recurring_emi_override,
    )

    assessment = None
    if prism_adapter is not None and impact.proposed_spend_paise is not None:
        assessment, prism_usage = await prism_adapter.triage_pre_spend(
            transcript=transcript,
            impact=impact,
            language=detected_language,
        )
        telemetry.append(prism_usage)
        if assessment is None:
            fallback_used = True

    guidance_text: str | None = None
    if llm_adapter is not None and impact.proposed_spend_paise is not None:
        guidance_text, llm_usage = await llm_adapter.generate_pre_spend_reflection(
            transcript=transcript,
            impact=impact,
            assessment=assessment,
            language=detected_language,
        )
        telemetry.append(llm_usage)

    if not guidance_text:
        fallback_used = True
        guidance_text = (
            f"{impact.deterministic_summary} Take a 24-hour pause if this purchase is not urgent."
        )

    audio_base64: str | None = None
    audio_mime_type_out: str | None = None
    if tts_adapter is not None and guidance_text:
        tts_lang = detected_language if language != "enhi" else "enhi"
        tts_res, tts_usage = await tts_adapter.synthesize_speech(
            guidance_text,
            language_code=tts_lang,
        )
        telemetry.append(tts_usage)
        if tts_res is not None:
            audio_base64 = tts_res.audio_base64
            audio_mime_type_out = tts_res.mime_type
        else:
            fallback_used = True

    await _insert_telemetry_records(settings.database_path, None, telemetry)

    return PreSpendResponse(
        transcript=transcript,
        detected_language=detected_language,
        proposed_spend_paise=impact.proposed_spend_paise,
        deterministic_budget_impact=impact,
        prism_assessment=assessment,
        guidance_text=guidance_text,
        audio_base64=audio_base64,
        audio_mime_type=audio_mime_type_out,
        fallback_used=fallback_used,
        disclaimer=PRE_SPEND_DISCLAIMER,
        telemetry=telemetry,
        latency_ms=int((time.monotonic() - started) * 1000),
    )
