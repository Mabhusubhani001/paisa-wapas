"""Integration tests for Milestone 2 multi-pack audits, fee review, and bill/pharma pipelines."""

from datetime import date
import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.rate_limit import SlidingWindowRateLimiter
from backend.config import get_settings
from backend.main import create_app
from backend.schemas.common import Provenance
from backend.schemas.extraction import BankTransactionRow, ExtractedDocument
from backend.schemas.telemetry import AdapterUsageRecord

DEMO_DIR = Path(__file__).resolve().parents[2] / "data" / "demo_packs"


class FakeDocAIAdapter:
    """Deterministic fake DocumentAIProtocol for Milestone 2 integration tests."""

    def __init__(self, doc: ExtractedDocument) -> None:
        self._doc = doc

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
                latency_ms=35,
                usage_source="provider_reported",
                provider_usage={"pages_processed": page_count},
                input_units=page_count,
                output_units=None,
                estimated_cost_paise=page_count * 100,
                pricing_table_version="2026-12-v1",
                status="ok",
                error_code=None,
            ),
        )


def _setup_app(tmp_path, monkeypatch):
    db_file = tmp_path / "m2_test.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    get_settings.cache_clear()
    app = create_app()
    app.state.prism_adapter = None
    app.state.llm_adapter = None
    app.state.rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)
    return app


def test_golden_pharmacy_and_kirana_demo_packs_are_reproducible(tmp_path, monkeypatch):
    app = _setup_app(tmp_path, monkeypatch)
    exp_pharma = json.loads((DEMO_DIR / "expected_pharmacy_outputs.json").read_text(encoding="utf-8"))
    exp_kirana = json.loads((DEMO_DIR / "expected_kirana_outputs.json").read_text(encoding="utf-8"))

    with TestClient(app) as client:
        pharma_res1 = client.post("/api/audit/demo/pharmacy_bill_synthetic")
        pharma_res2 = client.post("/api/audit/demo/pharmacy_bill_synthetic")
        assert pharma_res1.status_code == 200
        assert pharma_res1.json()["session"]["summary_metrics"] == exp_pharma["summary_metrics"]
        assert pharma_res1.json()["session"]["findings"] == exp_pharma["findings"]
        assert pharma_res2.json()["session"]["findings"] == exp_pharma["findings"]

        kirana_res = client.post("/api/audit/demo/kirana_bill_synthetic")
        assert kirana_res.status_code == 200
        assert kirana_res.json()["session"]["summary_metrics"] == exp_kirana["summary_metrics"]
        assert kirana_res.json()["session"]["findings"] == exp_kirana["findings"]


def test_credit_card_fee_review_enforces_effective_dates_and_non_accusatory_status(tmp_path, monkeypatch):
    app = _setup_app(tmp_path, monkeypatch)
    cc_doc = ExtractedDocument(
        doc_type="credit_card_bill",
        extraction_status="validated",
        transactions=[
            BankTransactionRow(
                txn_date=date(2026, 11, 10),
                description_redacted="SMS ALERT CHG Q3",
                amount_paise=1770,
                direction="debit",
                provenance=Provenance(page_no=1, row_index=0, raw_text_redacted="SMS ALERT CHG Q3 Rs 17.70"),
            ),
            BankTransactionRow(
                txn_date=date(2024, 3, 1),  # Prior to 2024-03-07 amendment effective date
                description_redacted="LATE PAYMENT FEE",
                amount_paise=75000,
                direction="debit",
                provenance=Provenance(page_no=1, row_index=1, raw_text_redacted="LATE PAYMENT FEE Rs 750.00"),
            ),
            BankTransactionRow(
                txn_date=date(2026, 11, 12),  # After 2024-03-07 effective date
                description_redacted="LATE PAYMENT FEE",
                amount_paise=75000,
                direction="debit",
                provenance=Provenance(page_no=1, row_index=2, raw_text_redacted="LATE PAYMENT FEE Rs 750.00"),
            ),
        ],
    )
    app.state.doc_ai_adapter = FakeDocAIAdapter(cc_doc)
    pdf_bytes = (DEMO_DIR / "bank_statement_synthetic.pdf").read_bytes()

    with TestClient(app) as client:
        res = client.post(
            "/api/audit/document",
            files={"file": ("cc.pdf", pdf_bytes, "application/pdf")},
            data={"doc_type": "credit_card_bill", "consent_acknowledged": "true"},
        )
        assert res.status_code == 200
        findings = res.json()["session"]["findings"]
        assert len(findings) == 3
        assert all(f["verification_status"] == "unverified" for f in findings)
        assert findings[0]["regulatory_basis"]["verification_status"] == "unresolved"
        assert findings[1]["regulatory_basis"]["verification_status"] == "not_applicable"
        assert findings[2]["regulatory_basis"]["verification_status"] == "verified"
        assert "illegal" not in res.text.lower()


def test_uploaded_partial_pharmacy_bill_caps_findings_at_unverified(tmp_path, monkeypatch):
    app = _setup_app(tmp_path, monkeypatch)
    partial_pharma = ExtractedDocument.model_validate_json(
        (DEMO_DIR / "pharmacy_bill_synthetic.json").read_text(encoding="utf-8")
    )
    partial_pharma = partial_pharma.model_copy(update={"extraction_status": "partial"})
    app.state.doc_ai_adapter = FakeDocAIAdapter(partial_pharma)
    pdf_bytes = (DEMO_DIR / "pharmacy_bill_synthetic.pdf").read_bytes()

    with TestClient(app) as client:
        res = client.post(
            "/api/audit/document",
            files={"file": ("rx.pdf", pdf_bytes, "application/pdf")},
            data={"doc_type": "pharmacy_bill", "consent_acknowledged": "true"},
        )
        assert res.status_code == 200
        findings = res.json()["session"]["findings"]
        assert len(findings) == 3
        assert all(f["verification_status"] == "unverified" for f in findings)
