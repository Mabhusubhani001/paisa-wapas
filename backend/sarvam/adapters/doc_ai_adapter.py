"""Isolated Sarvam Document AI (Sarvam Vision) adapter."""

import asyncio
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
import json
import time
from typing import Any

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.core.api_error import ApiError

from backend.engine.money import paise_to_rupees_str, rupees_to_paise
from backend.privacy.redactor import sanitize_text_for_storage
from backend.sarvam.adapters.protocols import DocTypeLiteral, UploadDocTypeLiteral
from backend.schemas.common import ExtractionStatus, Provenance
from backend.schemas.extraction import (
    BankTransactionRow,
    ExtractedDocument,
    InvoiceLineItem,
    PharmaAttributes,
)
from backend.schemas.telemetry import AdapterUsageRecord

DOC_AI_MODEL_NAME = "sarvam-vision-extract-basic"
DOC_AI_BASIC_PAISE_PER_PAGE = 100  # Rs 1.00 / page documented in doc-ai skill
_TERMINAL_STATES = frozenset({"completed", "partially_completed", "failed", "rejected"})
_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503})
_CONCRETE_DOC_TYPES = frozenset(
    {"bank_statement", "credit_card_bill", "pharmacy_bill", "kirana_bill"}
)
_CLASSIFY_CATEGORIES = [
    {
        "type": "bank_statement",
        "description": "A bank account or UPI savings transaction statement listing debits, credits, and balances.",
    },
    {
        "type": "credit_card_bill",
        "description": "A credit card monthly statement with due date, card transactions, and late or finance fees.",
    },
    {
        "type": "pharmacy_bill",
        "description": "A pharmacy, chemist, or medical store bill listing medicines, tablets, syrups, batch/expiry, or prescriptions.",
    },
    {
        "type": "kirana_bill",
        "description": "A grocery, kirana, supermarket, retail store, or pet store itemized GST invoice or cash memo.",
    },
]

_MIME_TO_EXT = {
    "application/pdf": ("document.pdf", "application/pdf"),
    "image/png": ("document.png", "image/png"),
    "image/jpeg": ("document.jpg", "image/jpeg"),
    "image/webp": ("document.webp", "image/webp"),
}

_TXN_SCHEMA = {
    "type": "object",
    "properties": {
        "language_detected": {"type": "string"},
        "transactions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "txn_date": {"type": "string", "description": "YYYY-MM-DD if visible"},
                    "description": {"type": "string"},
                    "amount_inr": {"type": "string", "description": "Numeric amount in INR"},
                    "direction": {"type": "string", "enum": ["debit", "credit"]},
                    "payment_channel": {"type": "string"},
                    "page_no": {"type": "integer"},
                    "row_index": {"type": "integer"},
                },
                "required": ["description", "amount_inr", "direction"],
            },
        },
    },
    "required": ["transactions"],
}

_INVOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "language_detected": {"type": "string"},
        "declared_subtotal_inr": {"type": "string"},
        "declared_discount_inr": {"type": "string"},
        "declared_tax_inr": {"type": "string"},
        "declared_grand_total_inr": {"type": "string"},
        "line_items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "item_name": {"type": "string"},
                    "quantity": {"type": "string"},
                    "mrp_inr": {"type": "string"},
                    "unit_price_inr": {"type": "string"},
                    "tax_inr": {"type": "string"},
                    "line_total_inr": {"type": "string"},
                    "active_ingredient": {"type": "string"},
                    "strength": {"type": "string"},
                    "dosage_form": {"type": "string"},
                    "formulation_type": {"type": "string"},
                    "pack_size": {"type": "integer"},
                    "page_no": {"type": "integer"},
                    "row_index": {"type": "integer"},
                },
                "required": ["item_name"],
            },
        },
    },
    "required": ["line_items"],
}


def _parse_iso_date(raw: Any) -> date | None:
    if not isinstance(raw, str):
        return None
    candidate = raw.strip()[:10]
    try:
        return date.fromisoformat(candidate)
    except ValueError:
        return None


def _parse_money_field(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        # Delegate to rupees_to_paise(str(...)) so currency prefixes & commas parse cleanly without float drift.
        return rupees_to_paise(str(raw))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse_positive_int(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    if isinstance(raw, str):
        digits = "".join(ch for ch in raw.strip() if ch.isdigit())
        if digits:
            val = int(digits)
            return val if val > 0 else None
    return None


def _parse_decimal_field(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None


def _extract_usage_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump(exclude_none=True)
    return None


class SarvamDocumentAIAdapter:
    """Async adapter wrapping Sarvam Document AI extract job lifecycle."""

    def __init__(
        self,
        api_key: str,
        *,
        pricing_table_version: str = "2026-12-v1",
        connect_timeout: float = 10.0,
        read_timeout: float = 45.0,
        poll_interval_seconds: float = 2.0,
        poll_timeout_seconds: float = 90.0,
    ) -> None:
        self._api_key = api_key
        self._pricing_table_version = pricing_table_version
        self._timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=30.0,
            pool=10.0,
        )
        self._poll_interval_seconds = poll_interval_seconds
        self._poll_timeout_seconds = poll_timeout_seconds

    def _build_usage_record(
        self,
        *,
        latency_ms: int,
        page_count: int,
        status: str,
        provider_usage: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> AdapterUsageRecord:
        usage_source = "provider_reported" if provider_usage else "local_estimate"
        return AdapterUsageRecord(
            sarvam_product="doc_ai",
            model_name=DOC_AI_MODEL_NAME,
            latency_ms=latency_ms,
            usage_source=usage_source,  # type: ignore[arg-type]
            provider_usage=provider_usage,
            input_units=page_count,
            output_units=None,
            estimated_cost_paise=page_count * DOC_AI_BASIC_PAISE_PER_PAGE,
            pricing_table_version=self._pricing_table_version,
            status=status,  # type: ignore[arg-type]
            error_code=error_code,
        )

    def _failed_result(
        self,
        doc_type: UploadDocTypeLiteral,
        reason: str,
        *,
        latency_ms: int,
        page_count: int,
        status: str,
        error_code: str,
        provider_usage: dict[str, Any] | None = None,
    ) -> tuple[ExtractedDocument, AdapterUsageRecord]:
        concrete_type: DocTypeLiteral = (
            "bank_statement" if doc_type == "auto" else doc_type  # type: ignore[assignment]
        )
        doc = ExtractedDocument(
            doc_type=concrete_type,
            language_detected="en-IN",
            extraction_status="failed",
            extraction_confidence=None,
            validation_errors=[reason],
        )
        usage = self._build_usage_record(
            latency_ms=latency_ms,
            page_count=page_count,
            status=status,
            provider_usage=provider_usage,
            error_code=error_code,
        )
        return doc, usage

    def _normalize_payload(
        self,
        raw_result: Any,
        *,
        doc_type: DocTypeLiteral,
        job_status: str,
    ) -> ExtractedDocument:
        if not isinstance(raw_result, dict):
            return ExtractedDocument(
                doc_type=doc_type,
                extraction_status="failed",
                validation_errors=["Document AI returned a non-object result payload."],
            )

        language_detected = str(raw_result.get("language_detected") or "en-IN")
        validation_errors: list[str] = []

        if doc_type in ("bank_statement", "credit_card_bill"):
            raw_rows = raw_result.get("transactions")
            if not isinstance(raw_rows, list) or len(raw_rows) == 0:
                return ExtractedDocument(
                    doc_type=doc_type,
                    language_detected=language_detected,
                    extraction_status="failed",
                    validation_errors=["No transaction rows were extracted from the document."],
                )

            parsed_rows: list[BankTransactionRow] = []
            for idx, item in enumerate(raw_rows):
                if not isinstance(item, dict):
                    validation_errors.append(f"Row {idx} was not an object.")
                    continue
                desc = sanitize_text_for_storage(str(item.get("description") or "").strip())
                amt_paise = _parse_money_field(item.get("amount_inr"))
                direction = str(item.get("direction") or "").strip().lower()
                if not desc or amt_paise is None or amt_paise < 0 or direction not in ("debit", "credit"):
                    validation_errors.append(f"Row {idx} failed required field validation.")
                    continue
                txn_date = _parse_iso_date(item.get("txn_date"))
                if txn_date is None:
                    validation_errors.append(f"Row {idx} lacked a valid ISO date.")
                page_no = item.get("page_no") if isinstance(item.get("page_no"), int) and item.get("page_no") >= 1 else 1
                row_index = item.get("row_index") if isinstance(item.get("row_index"), int) and item.get("row_index") >= 0 else idx
                raw_summary = sanitize_text_for_storage(
                    f"{txn_date.isoformat() if txn_date else 'undated'} | {desc} | {direction.upper()} {paise_to_rupees_str(amt_paise)}"
                )
                parsed_rows.append(
                    BankTransactionRow(
                        txn_date=txn_date,
                        description_redacted=desc,
                        amount_paise=amt_paise,
                        direction=direction,  # type: ignore[arg-type]
                        payment_channel=str(item.get("payment_channel")) if item.get("payment_channel") else None,
                        provenance=Provenance(
                            page_no=page_no,
                            row_index=row_index,
                            raw_text_redacted=raw_summary,
                        ),
                    )
                )

            if not parsed_rows:
                return ExtractedDocument(
                    doc_type=doc_type,
                    language_detected=language_detected,
                    extraction_status="failed",
                    validation_errors=validation_errors or ["All extracted rows failed validation."],
                )
            status: ExtractionStatus = (
                "partial"
                if (validation_errors or job_status == "partially_completed")
                else "validated"
            )
            return ExtractedDocument(
                doc_type=doc_type,
                language_detected=language_detected,
                extraction_status=status,
                validation_errors=validation_errors,
                transactions=parsed_rows,
            )

        raw_items = raw_result.get("line_items")
        if not isinstance(raw_items, list) or len(raw_items) == 0:
            return ExtractedDocument(
                doc_type=doc_type,
                language_detected=language_detected,
                extraction_status="failed",
                validation_errors=["No line items were extracted from the bill."],
            )
        parsed_items: list[InvoiceLineItem] = []
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict) or not str(item.get("item_name") or "").strip():
                validation_errors.append(f"Line item {idx} failed validation.")
                continue
            name = sanitize_text_for_storage(str(item["item_name"]).strip())
            qty = _parse_decimal_field(item.get("quantity"))
            mrp_paise = _parse_money_field(item.get("mrp_inr"))
            unit_price_paise = _parse_money_field(item.get("unit_price_inr"))
            tax_paise = _parse_money_field(item.get("tax_inr"))
            line_total_paise = _parse_money_field(item.get("line_total_inr"))
            page_no = item.get("page_no") if isinstance(item.get("page_no"), int) and item.get("page_no") >= 1 else 1
            row_index = item.get("row_index") if isinstance(item.get("row_index"), int) and item.get("row_index") >= 0 else idx
            pharma = None
            if doc_type == "pharmacy_bill":
                pharma = PharmaAttributes(
                    active_ingredient=item.get("active_ingredient"),
                    strength=item.get("strength"),
                    dosage_form=item.get("dosage_form"),
                    formulation_type=item.get("formulation_type"),
                    pack_size=_parse_positive_int(item.get("pack_size")),
                )
            parts = [name]
            if qty is not None:
                parts.append(f"Qty {qty}")
            if mrp_paise is not None:
                parts.append(f"MRP {paise_to_rupees_str(mrp_paise)}")
            if unit_price_paise is not None:
                parts.append(f"Rate {paise_to_rupees_str(unit_price_paise)}")
            if line_total_paise is not None:
                parts.append(f"Total {paise_to_rupees_str(line_total_paise)}")
            parsed_items.append(
                InvoiceLineItem(
                    item_name=name,
                    quantity=qty,
                    mrp_paise=mrp_paise,
                    unit_price_paise=unit_price_paise,
                    tax_paise=tax_paise,
                    line_total_paise=line_total_paise,
                    pharma_attributes=pharma,
                    provenance=Provenance(
                        page_no=page_no,
                        row_index=row_index,
                        raw_text_redacted=sanitize_text_for_storage(" | ".join(parts)),
                    ),
                )
            )
        if not parsed_items:
            return ExtractedDocument(
                doc_type=doc_type,
                language_detected=language_detected,
                extraction_status="failed",
                validation_errors=validation_errors or ["All line items failed validation."],
            )
        inv_status: ExtractionStatus = (
            "partial"
            if (validation_errors or job_status == "partially_completed")
            else "validated"
        )
        return ExtractedDocument(
            doc_type=doc_type,
            language_detected=language_detected,
            extraction_status=inv_status,
            validation_errors=validation_errors,
            declared_subtotal_paise=_parse_money_field(raw_result.get("declared_subtotal_inr")),
            declared_discount_paise=_parse_money_field(raw_result.get("declared_discount_inr")),
            declared_tax_paise=_parse_money_field(raw_result.get("declared_tax_inr")),
            declared_grand_total_paise=_parse_money_field(raw_result.get("declared_grand_total_inr")),
            line_items=parsed_items,
        )

    async def _poll_until_terminal(
        self,
        client: AsyncSarvamAI,
        job_id: str,
        *,
        deadline: float,
    ) -> tuple[str, Any] | None:
        """Poll Document AI job status until terminal or deadline exceeded."""
        while True:
            last_status_obj = await client.doc_ai.get_status(job_id=job_id)
            job_status = str(last_status_obj.status).lower()
            if job_status in _TERMINAL_STATES:
                return job_status, last_status_obj
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(self._poll_interval_seconds)

    async def _classify_doc_type(
        self,
        client: AsyncSarvamAI,
        *,
        file_bytes: bytes,
        filename: str,
        content_type: str,
        language: str,
        deadline: float,
    ) -> DocTypeLiteral:
        """Auto-detect document type using Sarvam Document AI classify."""
        try:
            job = await client.doc_ai.classify(
                file=[(filename, BytesIO(file_bytes), content_type)],
                language=language,
                request={"config": {"categories": _CLASSIFY_CATEGORIES}},
            )
            polled = await self._poll_until_terminal(client, job.job_id, deadline=deadline)
            if polled is None:
                return "kirana_bill"
            job_status, _ = polled
            if job_status not in ("completed", "partially_completed"):
                return "kirana_bill"
            res = await client.doc_ai.get_results(job_id=job.job_id)
            result_obj = getattr(res, "result", None)
            cand = getattr(result_obj, "type", None) or getattr(result_obj, "suggested_type", None)
            if isinstance(cand, str) and cand in _CONCRETE_DOC_TYPES:
                return cand  # type: ignore[return-value]
        except Exception:
            pass
        return "kirana_bill"

    async def extract_document(
        self,
        file_bytes: bytes,
        *,
        mime_type: str,
        doc_type: UploadDocTypeLiteral,
        page_count: int = 1,
        language: str = "en-IN",
    ) -> tuple[ExtractedDocument, AdapterUsageRecord]:
        started = time.monotonic()
        if not self._api_key or self._api_key == "your_sarvam_api_key_here":
            return self._failed_result(
                doc_type,
                "Sarvam API key is not configured on the backend.",
                latency_ms=int((time.monotonic() - started) * 1000),
                page_count=page_count,
                status="error",
                error_code="missing_api_key",
            )

        filename, content_type = _MIME_TO_EXT.get(mime_type, ("document.pdf", "application/pdf"))

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as http_client:
                client = AsyncSarvamAI(
                    api_subscription_key=self._api_key,
                    httpx_client=http_client,
                )
                deadline = time.monotonic() + self._poll_timeout_seconds
                resolved_doc_type: DocTypeLiteral
                if doc_type == "auto":
                    resolved_doc_type = await self._classify_doc_type(
                        client,
                        file_bytes=file_bytes,
                        filename=filename,
                        content_type=content_type,
                        language=language,
                        deadline=deadline,
                    )
                else:
                    resolved_doc_type = doc_type

                schema = (
                    _TXN_SCHEMA
                    if resolved_doc_type in ("bank_statement", "credit_card_bill")
                    else _INVOICE_SCHEMA
                )

                job = None
                for attempt in range(2):
                    try:
                        job = await client.doc_ai.extract(
                            file=[(filename, BytesIO(file_bytes), content_type)],
                            schema=json.dumps(schema),
                            language=language,
                            output_format="json",
                            mode="basic",
                        )
                        break
                    except ApiError as api_err:
                        if api_err.status_code in _RETRYABLE_STATUS_CODES and attempt == 0:
                            await asyncio.sleep(1.0)
                            continue
                        raise

                if job is None:
                    raise RuntimeError("Document AI job creation returned None.")

                polled = await self._poll_until_terminal(client, job.job_id, deadline=deadline)
                if polled is None:
                    return self._failed_result(
                        resolved_doc_type,
                        "Document AI extraction timed out while waiting for completion.",
                        latency_ms=int((time.monotonic() - started) * 1000),
                        page_count=page_count,
                        status="timeout",
                        error_code="poll_timeout",
                    )
                job_status, last_status_obj = polled

                if job_status in ("failed", "rejected"):
                    return self._failed_result(
                        resolved_doc_type,
                        "Document AI could not extract this document cleanly. Please retry with a clearer scan.",
                        latency_ms=int((time.monotonic() - started) * 1000),
                        page_count=page_count,
                        status="error",
                        error_code=f"doc_ai_{job_status}",
                        provider_usage=_extract_usage_dict(getattr(last_status_obj, "usage", None)),
                    )

                results = await client.doc_ai.get_results(job_id=job.job_id)
                provider_usage = _extract_usage_dict(getattr(results, "usage", None)) or _extract_usage_dict(
                    getattr(last_status_obj, "usage", None)
                )
                raw_payload = getattr(results, "result", None)
                extracted = self._normalize_payload(
                    raw_payload,
                    doc_type=resolved_doc_type,
                    job_status=job_status,
                )
                latency_ms = int((time.monotonic() - started) * 1000)
                usage_status = "ok" if extracted.extraction_status != "failed" else "error"
                return extracted, self._build_usage_record(
                    latency_ms=latency_ms,
                    page_count=page_count,
                    status=usage_status,
                    provider_usage=provider_usage,
                    error_code=None if usage_status == "ok" else "extraction_validation_failed",
                )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return self._failed_result(
                doc_type,
                "Document AI request timed out.",
                latency_ms=int((time.monotonic() - started) * 1000),
                page_count=page_count,
                status="timeout",
                error_code="timeout",
            )
        except ApiError as api_err:
            code = f"http_{api_err.status_code}" if api_err.status_code else "api_error"
            return self._failed_result(
                doc_type,
                "Document AI service returned an error. Deterministic analysis skipped safely.",
                latency_ms=int((time.monotonic() - started) * 1000),
                page_count=page_count,
                status="error",
                error_code=code,
            )
        except Exception:
            return self._failed_result(
                doc_type,
                "Unexpected error during Document AI extraction.",
                latency_ms=int((time.monotonic() - started) * 1000),
                page_count=page_count,
                status="error",
                error_code="unexpected_adapter_error",
            )
