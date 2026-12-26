"""Integration & failure-simulation tests for audit API and Document AI adapter."""

from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace

import aiosqlite
from fastapi.testclient import TestClient
import httpx
from sarvamai.core.api_error import ApiError

from backend.api.rate_limit import SlidingWindowRateLimiter
from backend.config import get_settings
from backend.main import create_app
from backend.sarvam.adapters.doc_ai_adapter import SarvamDocumentAIAdapter
from backend.schemas.common import Provenance
from backend.schemas.extraction import BankTransactionRow, ExtractedDocument
from backend.schemas.telemetry import AdapterUsageRecord

DEMO_DIR = Path(__file__).resolve().parents[2] / "data" / "demo_packs"


class FakeDocAIAdapter:
    """Deterministic fake DocumentAIProtocol for API integration tests."""

    def __init__(self, doc: ExtractedDocument, status: str = "ok") -> None:
        self._doc = doc
        self._status = status

    async def extract_document(
        self,
        file_bytes: bytes,
        *,
        mime_type: str,
        doc_type: str,
        page_count: int = 1,
        language: str = "en-IN",
    ) -> tuple[ExtractedDocument, AdapterUsageRecord]:
        return (
            self._doc,
            AdapterUsageRecord(
                sarvam_product="doc_ai",
                model_name="sarvam-vision-extract-basic",
                latency_ms=42,
                usage_source="provider_reported",
                provider_usage={"pages_processed": page_count},
                input_units=page_count,
                output_units=None,
                estimated_cost_paise=page_count * 100,
                pricing_table_version="2026-12-v1",
                status=self._status,  # type: ignore[arg-type]
                error_code=None if self._status == "ok" else "simulated_failure",
            ),
        )


def _setup_app(tmp_path, monkeypatch, *, rate_limit: int = 20):
    db_file = tmp_path / "audit_test.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("SARVAM_API_KEY", "test-key-never-leaked")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", str(rate_limit))
    get_settings.cache_clear()
    app = create_app()
    app.state.prism_adapter = None
    app.state.llm_adapter = None
    app.state.rate_limiter = SlidingWindowRateLimiter(max_requests=rate_limit, window_seconds=60)
    return app, db_file


def test_consent_and_magic_byte_validation_on_upload(tmp_path, monkeypatch):
    app, _ = _setup_app(tmp_path, monkeypatch)
    pdf_bytes = (DEMO_DIR / "bank_statement_synthetic.pdf").read_bytes()

    with TestClient(app) as client:
        no_consent = client.post(
            "/api/audit/document",
            files={"file": ("stmt.pdf", pdf_bytes, "application/pdf")},
            data={"doc_type": "bank_statement", "consent_acknowledged": "false"},
        )
        assert no_consent.status_code == 400
        assert no_consent.json()["error_code"] == "consent_required"

        bad_magic = client.post(
            "/api/audit/document",
            files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
            data={"doc_type": "bank_statement", "consent_acknowledged": "true"},
        )
        assert bad_magic.status_code == 400
        assert bad_magic.json()["error_code"] == "unsupported_file_type"


def test_upload_end_to_end_session_reload_and_delete(tmp_path, monkeypatch):
    app, db_file = _setup_app(tmp_path, monkeypatch)
    extracted = ExtractedDocument.model_validate_json(
        (DEMO_DIR / "bank_statement_synthetic.json").read_text(encoding="utf-8")
    )
    app.state.doc_ai_adapter = FakeDocAIAdapter(extracted)
    pdf_bytes = (DEMO_DIR / "bank_statement_synthetic.pdf").read_bytes()

    with TestClient(app) as client:
        res = client.post(
            "/api/audit/document",
            files={"file": ("stmt.pdf", pdf_bytes, "application/pdf")},
            data={
                "doc_type": "bank_statement",
                "consent_acknowledged": "true",
                "redact_pii": "true",
                "language": "en-IN",
            },
        )
        assert res.status_code == 200
        body = res.json()
        session = body["session"]
        assert session["extraction_status"] == "validated"
        assert session["redaction_check_status"] == "passed_automated_check"
        assert session["summary_metrics"]["finding_count"] == 3
        assert len(body["extracted_preview"]) == 11
        assert body["telemetry"][0]["usage_source"] == "provider_reported"
        assert "test-key-never-leaked" not in res.text

        sid = session["session_id"]
        reloaded = client.get(f"/api/sessions/{sid}")
        assert reloaded.status_code == 200
        assert reloaded.json()["session_id"] == sid
        assert reloaded.json()["is_synthetic_demo"] is False
        assert reloaded.json()["redaction_check_status"] == "passed_automated_check"

        deleted = client.delete(f"/api/sessions/{sid}")
        assert deleted.status_code == 200
        assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_partial_extraction_never_produces_confirmed_finding(tmp_path, monkeypatch):
    app, _ = _setup_app(tmp_path, monkeypatch)
    partial_doc = ExtractedDocument(
        doc_type="bank_statement",
        extraction_status="partial",
        validation_errors=["Row 2 lacked date"],
        transactions=[
            BankTransactionRow(
                txn_date=date(2026, 9, 5),
                description_redacted="UPI/OTT/1111",
                amount_paise=29900,
                direction="debit",
                provenance=Provenance(page_no=1, row_index=0, raw_text_redacted="UPI/OTT/1111"),
            ),
            BankTransactionRow(
                txn_date=date(2026, 10, 5),
                description_redacted="UPI/OTT/2222",
                amount_paise=29900,
                direction="debit",
                provenance=Provenance(page_no=1, row_index=1, raw_text_redacted="UPI/OTT/2222"),
            ),
        ],
    )
    app.state.doc_ai_adapter = FakeDocAIAdapter(partial_doc)
    pdf_bytes = (DEMO_DIR / "bank_statement_synthetic.pdf").read_bytes()

    with TestClient(app) as client:
        res = client.post(
            "/api/audit/document",
            files={"file": ("stmt.pdf", pdf_bytes, "application/pdf")},
            data={"doc_type": "bank_statement", "consent_acknowledged": "true"},
        )
        assert res.status_code == 200
        findings = res.json()["session"]["findings"]
        assert len(findings) == 1
        assert findings[0]["verification_status"] == "unverified"


def test_rate_limiter_blocks_excess_requests(tmp_path, monkeypatch):
    app, _ = _setup_app(tmp_path, monkeypatch, rate_limit=2)
    extracted = ExtractedDocument(doc_type="bank_statement", extraction_status="failed")
    app.state.doc_ai_adapter = FakeDocAIAdapter(extracted, status="error")
    pdf_bytes = (DEMO_DIR / "bank_statement_synthetic.pdf").read_bytes()

    with TestClient(app) as client:
        for _ in range(2):
            res = client.post(
                "/api/audit/document",
                files={"file": ("stmt.pdf", pdf_bytes, "application/pdf")},
                data={"doc_type": "bank_statement", "consent_acknowledged": "true"},
            )
            assert res.status_code == 200
        blocked = client.post(
            "/api/audit/document",
            files={"file": ("stmt.pdf", pdf_bytes, "application/pdf")},
            data={"doc_type": "bank_statement", "consent_acknowledged": "true"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error_code"] == "rate_limit_exceeded"


def test_golden_synthetic_demo_pack_matches_expected_snapshot(tmp_path, monkeypatch):
    app, db_file = _setup_app(tmp_path, monkeypatch)
    expected = json.loads((DEMO_DIR / "expected_outputs.json").read_text(encoding="utf-8"))

    with TestClient(app) as client:
        missing = client.post("/api/audit/demo/does_not_exist")
        assert missing.status_code == 404

        res = client.post("/api/audit/demo/bank_statement_synthetic")
        assert res.status_code == 200
        session = res.json()["session"]
        assert session["is_synthetic_demo"] is True
        assert session["summary_metrics"] == expected["summary_metrics"]
        assert session["findings"] == expected["findings"]

        # Verify session exists in SQLite
        assert db_file.exists()


async def test_doc_ai_adapter_failure_simulations(monkeypatch):
    adapter = SarvamDocumentAIAdapter(
        api_key="test-key",
        poll_interval_seconds=0.0,
        poll_timeout_seconds=1.0,
    )

    class TimeoutClient:
        def __init__(self, **_kwargs):
            self.doc_ai = self

        async def extract(self, **_kwargs):
            raise httpx.ReadTimeout("simulated timeout")

    monkeypatch.setattr("backend.sarvam.adapters.doc_ai_adapter.AsyncSarvamAI", TimeoutClient)
    doc_t, usage_t = await adapter.extract_document(
        b"%PDF-1.4", mime_type="application/pdf", doc_type="bank_statement"
    )
    assert doc_t.extraction_status == "failed"
    assert doc_t.transactions == []
    assert usage_t.status == "timeout"

    class Http429Client:
        def __init__(self, **_kwargs):
            self.doc_ai = self

        async def extract(self, **_kwargs):
            raise ApiError(status_code=429, body={"message": "rate limit"})

    monkeypatch.setattr("backend.sarvam.adapters.doc_ai_adapter.AsyncSarvamAI", Http429Client)
    monkeypatch.setattr("backend.sarvam.adapters.doc_ai_adapter.asyncio.sleep", _noop_sleep)
    doc_429, usage_429 = await adapter.extract_document(
        b"%PDF-1.4", mime_type="application/pdf", doc_type="bank_statement"
    )
    assert doc_429.extraction_status == "failed"
    assert usage_429.error_code == "http_429"

    class Http500Client:
        def __init__(self, **_kwargs):
            self.doc_ai = self

        async def extract(self, **_kwargs):
            raise ApiError(status_code=500, body={"message": "server down"})

    monkeypatch.setattr("backend.sarvam.adapters.doc_ai_adapter.AsyncSarvamAI", Http500Client)
    doc_500, usage_500 = await adapter.extract_document(
        b"%PDF-1.4", mime_type="application/pdf", doc_type="bank_statement"
    )
    assert doc_500.extraction_status == "failed"
    assert usage_500.error_code == "http_500"

    class MalformedResultClient:
        def __init__(self, **_kwargs):
            self.doc_ai = self

        async def extract(self, **_kwargs):
            return SimpleNamespace(job_id="job-1", status="accepted")

        async def get_status(self, **_kwargs):
            return SimpleNamespace(status="completed", usage={"pages_processed": 1})

        async def get_results(self, **_kwargs):
            return SimpleNamespace(result={"transactions": []}, usage={"pages_processed": 1})

    monkeypatch.setattr("backend.sarvam.adapters.doc_ai_adapter.AsyncSarvamAI", MalformedResultClient)
    doc_bad, usage_bad = await adapter.extract_document(
        b"%PDF-1.4", mime_type="application/pdf", doc_type="bank_statement"
    )
    assert doc_bad.extraction_status == "failed"
    assert usage_bad.usage_source == "provider_reported"
    assert usage_bad.error_code == "extraction_validation_failed"


async def _noop_sleep(_seconds: float) -> None:
    return None


async def test_doc_ai_adapter_auto_detect_classify_routes_to_invoice_schema(monkeypatch):
    adapter = SarvamDocumentAIAdapter(
        api_key="test-key",
        poll_interval_seconds=0.0,
        poll_timeout_seconds=1.0,
    )
    seen_schemas: list[str] = []

    class AutoClassifyClient:
        def __init__(self, **_kwargs):
            self.doc_ai = self

        async def classify(self, **_kwargs):
            return SimpleNamespace(job_id="cls-1", status="accepted")

        async def extract(self, **kwargs):
            seen_schemas.append(kwargs["schema"])
            return SimpleNamespace(job_id="ext-1", status="accepted")

        async def get_status(self, **_kwargs):
            return SimpleNamespace(status="completed", usage={"pages_processed": 1})

        async def get_results(self, *, job_id: str, **_kwargs):
            if job_id == "cls-1":
                return SimpleNamespace(
                    result=SimpleNamespace(type="kirana_bill", suggested_type=None),
                    usage={"pages_processed": 1},
                )
            return SimpleNamespace(
                result={
                    "declared_grand_total_inr": "2680.00",
                    "line_items": [
                        {
                            "item_name": "RENAL N 70G CANDIOLI",
                            "quantity": "1",
                            "mrp_inr": "2590.00",
                            "unit_price_inr": "2680.00",
                            "line_total_inr": "2680.00",
                        }
                    ],
                },
                usage={"pages_processed": 1},
            )

    monkeypatch.setattr("backend.sarvam.adapters.doc_ai_adapter.AsyncSarvamAI", AutoClassifyClient)
    doc, usage = await adapter.extract_document(
        b"%PDF-1.4", mime_type="application/pdf", doc_type="auto"
    )
    assert doc.doc_type == "kirana_bill"
    assert doc.extraction_status == "validated"
    assert doc.line_items[0].mrp_paise == 259000
    assert doc.line_items[0].unit_price_paise == 268000
    assert "mrp_inr" in seen_schemas[0]
    assert usage.status == "ok"
