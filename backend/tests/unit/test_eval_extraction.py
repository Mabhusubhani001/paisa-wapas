"""Unit tests for extraction evaluation metrics and malformed-downgrade safety gate."""

from backend.eval.eval_extraction import (
    compute_extraction_completeness,
    run_offline_evaluation,
    verify_malformed_downgrade_gate,
)
from backend.schemas.common import Provenance
from backend.schemas.extraction import ExtractedDocument, InvoiceLineItem


def test_offline_extraction_eval_and_downgrade_gate_pass() -> None:
    gate = verify_malformed_downgrade_gate()
    assert gate["malformed_bank_status"] == "partial"
    assert gate["malformed_invoice_status"] == "partial"
    assert gate["failed_doc_status"] == "failed"
    assert gate["confirmed_findings_count"] == 0
    assert gate["gate_passed"] is True

    offline = run_offline_evaluation()
    assert offline["malformed_downgrade_gate"]["gate_passed"] is True
    assert (
        offline["golden_schema_baseline"]["bank_statement_synthetic"][
            "overall_field_completeness"
        ]
        == 1.0
    )


def test_compute_extraction_completeness_scores_partial_invoice_accurately() -> None:
    expected = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="validated",
        declared_grand_total_paise=50000,
        line_items=[
            InvoiceLineItem(
                item_name="A",
                quantity=2,  # type: ignore[arg-type]
                unit_price_paise=10000,
                line_total_paise=20000,
                provenance=Provenance(page_no=1, row_index=0, raw_text_redacted="A"),
            ),
            InvoiceLineItem(
                item_name="B",
                quantity=1,  # type: ignore[arg-type]
                unit_price_paise=30000,
                line_total_paise=30000,
                provenance=Provenance(page_no=1, row_index=1, raw_text_redacted="B"),
            ),
        ],
    )
    partial = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="partial",
        declared_grand_total_paise=50000,
        line_items=[
            InvoiceLineItem(
                item_name="A",
                quantity=None,
                unit_price_paise=10000,
                line_total_paise=20000,
                provenance=Provenance(page_no=1, row_index=0, raw_text_redacted="A"),
            )
        ],
    )

    metrics = compute_extraction_completeness(extracted=partial, expected=expected)
    assert metrics["row_recall"] == 0.5
    assert metrics["field_rates"]["quantity"] == 0.0
    assert metrics["field_rates"]["item_name"] == 1.0
    assert metrics["declared_grand_total_match"] is True
