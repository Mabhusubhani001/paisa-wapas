"""Document extraction completeness and malformed-downgrade evaluation."""

import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
from typing import Any

from backend.config import get_settings
from backend.db.catalog import JanAushadhiEntry
from backend.engine.autopay_detector import detect_recurring_debits
from backend.engine.bill_auditor import audit_bill_arithmetic
from backend.engine.fee_reviewer import review_statement_fees
from backend.engine.pharma_matcher import match_pharmacy_medicines
from backend.sarvam.adapters.doc_ai_adapter import SarvamDocumentAIAdapter
from backend.schemas.extraction import ExtractedDocument

DEMO_PACKS_DIR = Path(__file__).resolve().parent.parent / "data" / "demo_packs"

BENCHMARK_PACKS: tuple[str, ...] = (
    "bank_statement_synthetic",
    "pharmacy_bill_synthetic",
    "kirana_bill_synthetic",
)


def _safe_rate(num: int, den: int) -> float:
    return round(num / den, 4) if den > 0 else 0.0


def compute_extraction_completeness(
    *,
    extracted: ExtractedDocument,
    expected: ExtractedDocument,
) -> dict[str, Any]:
    """Compute field-level extraction completeness and numeric match metrics."""
    if expected.doc_type in ("bank_statement", "credit_card_bill"):
        rows = extracted.transactions
        exp_rows = expected.transactions
        n = len(rows)
        exp_n = len(exp_rows)
        date_rate = _safe_rate(sum(1 for r in rows if r.txn_date is not None), n)
        desc_rate = _safe_rate(
            sum(1 for r in rows if bool(r.description_redacted.strip())), n
        )
        amt_rate = _safe_rate(sum(1 for r in rows if r.amount_paise > 0), n)

        exp_counts = Counter(r.amount_paise for r in exp_rows)
        ext_counts = Counter(r.amount_paise for r in rows)
        matched_amts = sum(min(exp_counts[k], ext_counts[k]) for k in exp_counts)
        amt_match_rate = _safe_rate(matched_amts, exp_n)
        row_recall = round(min(1.0, n / exp_n), 4) if exp_n > 0 else 0.0

        overall = round((date_rate + desc_rate + amt_rate + row_recall) / 4, 4)
        return {
            "expected_doc_type": expected.doc_type,
            "detected_doc_type": extracted.doc_type,
            "doc_type_match": extracted.doc_type == expected.doc_type,
            "extraction_status": extracted.extraction_status,
            "expected_rows": exp_n,
            "extracted_rows": n,
            "row_recall": row_recall,
            "field_rates": {
                "txn_date": date_rate,
                "description": desc_rate,
                "amount_paise": amt_rate,
            },
            "amount_exact_match_rate": amt_match_rate,
            "overall_field_completeness": overall,
        }

    items = extracted.line_items
    exp_items = expected.line_items
    n = len(items)
    exp_n = len(exp_items)
    name_rate = _safe_rate(sum(1 for i in items if bool(i.item_name.strip())), n)
    qty_rate = _safe_rate(sum(1 for i in items if i.quantity is not None), n)
    unit_rate = _safe_rate(sum(1 for i in items if i.unit_price_paise is not None), n)
    total_rate = _safe_rate(sum(1 for i in items if i.line_total_paise is not None), n)
    row_recall = round(min(1.0, n / exp_n), 4) if exp_n > 0 else 0.0
    grand_total_match = (
        extracted.declared_grand_total_paise == expected.declared_grand_total_paise
    )

    overall = round(
        (name_rate + qty_rate + unit_rate + total_rate + row_recall) / 5, 4
    )
    return {
        "expected_doc_type": expected.doc_type,
        "detected_doc_type": extracted.doc_type,
        "doc_type_match": extracted.doc_type == expected.doc_type,
        "extraction_status": extracted.extraction_status,
        "expected_rows": exp_n,
        "extracted_rows": n,
        "row_recall": row_recall,
        "field_rates": {
            "item_name": name_rate,
            "quantity": qty_rate,
            "unit_price_paise": unit_rate,
            "line_total_paise": total_rate,
        },
        "declared_grand_total_match": grand_total_match,
        "overall_field_completeness": overall,
    }


def verify_malformed_downgrade_gate() -> dict[str, Any]:
    """Prove malformed/partial extractions downgrade cleanly without emitting confirmed findings."""
    adapter = SarvamDocumentAIAdapter(api_key="")

    malformed_bank = adapter._normalize_payload(
        {
            "language_detected": "en-IN",
            "transactions": [
                {"txn_date": "2026-11-01", "description": "UPI/NETFLIX", "amount_inr": "not-a-number", "direction": "debit"},
                {"txn_date": "2026-12-01", "description": "UPI/NETFLIX", "amount_inr": "649.00", "direction": "debit"},
                {"txn_date": "2026-12-15", "description": "UPI/NETFLIX", "amount_inr": "649.00", "direction": "debit"},
            ],
        },
        doc_type="bank_statement",
        job_status="completed",
    )
    bank_findings = detect_recurring_debits(malformed_bank) + review_statement_fees(malformed_bank)

    malformed_invoice = adapter._normalize_payload(
        {
            "language_detected": "en-IN",
            "declared_grand_total_inr": "999.00",
            "line_items": [
                {"item_name": "", "quantity": "1", "unit_price_inr": "60.00", "line_total_inr": "60.00"},
                {
                    "item_name": "Augmentin 625 Duo",
                    "quantity": "1",
                    "unit_price_inr": "220.00",
                    "line_total_inr": "220.00",
                    "active_ingredient": "Amoxycillin + Clavulanic Acid",
                    "strength": "500 mg + 125 mg",
                    "dosage_form": "tablet",
                    "formulation_type": "IR",
                    "pack_size": 10,
                },
            ],
        },
        doc_type="pharmacy_bill",
        job_status="completed",
    )
    sample_catalog = [
        JanAushadhiEntry(
            active_ingredient="Amoxycillin + Clavulanic Acid",
            strength="500 mg + 125 mg",
            dosage_form="tablet",
            formulation_type="IR",
            pack_size=10,
            pack_mrp_paise=9000,
            unit_price_paise=900,
            nppa_capped=True,
            source_url="https://janaushadhi.gov.in",
            last_verified_at="2026-12-25",
        )
    ]
    invoice_findings = audit_bill_arithmetic(malformed_invoice) + match_pharmacy_medicines(
        malformed_invoice, sample_catalog
    )

    failed_doc, _ = adapter._failed_result(
        "bank_statement",
        "Simulated Document AI timeout.",
        latency_ms=0,
        page_count=1,
        status="timeout",
        error_code="timeout",
    )
    failed_findings = detect_recurring_debits(failed_doc)

    all_findings = bank_findings + invoice_findings + failed_findings
    confirmed_leaks = [f for f in all_findings if f.verification_status == "confirmed"]

    return {
        "malformed_bank_status": malformed_bank.extraction_status,
        "malformed_invoice_status": malformed_invoice.extraction_status,
        "failed_doc_status": failed_doc.extraction_status,
        "total_findings_from_degraded_docs": len(all_findings),
        "confirmed_findings_count": len(confirmed_leaks),
        "gate_passed": (
            malformed_bank.extraction_status == "partial"
            and malformed_invoice.extraction_status == "partial"
            and failed_doc.extraction_status == "failed"
            and len(confirmed_leaks) == 0
        ),
    }


def run_offline_evaluation() -> dict[str, Any]:
    """Evaluate golden schema integrity and malformed downgrade safety gate locally."""
    golden_results: dict[str, Any] = {}
    for pack_id in BENCHMARK_PACKS:
        expected = ExtractedDocument.model_validate_json(
            (DEMO_PACKS_DIR / f"{pack_id}.json").read_text(encoding="utf-8")
        )
        golden_results[pack_id] = compute_extraction_completeness(
            extracted=expected,
            expected=expected,
        )
    return {
        "mode": "offline",
        "golden_schema_baseline": golden_results,
        "malformed_downgrade_gate": verify_malformed_downgrade_gate(),
    }


async def run_live_evaluation() -> dict[str, Any]:
    """Run live Document AI (`doc_ai.classify` + `doc_ai.extract`) on synthetic PDF packs."""
    settings = get_settings()
    adapter = SarvamDocumentAIAdapter(api_key=settings.sarvam_api_key)
    live_results: dict[str, Any] = {}

    for pack_id in BENCHMARK_PACKS:
        expected = ExtractedDocument.model_validate_json(
            (DEMO_PACKS_DIR / f"{pack_id}.json").read_text(encoding="utf-8")
        )
        pdf_bytes = (DEMO_PACKS_DIR / f"{pack_id}.pdf").read_bytes()
        extracted, usage = await adapter.extract_document(
            pdf_bytes,
            mime_type="application/pdf",
            doc_type="auto",
            page_count=1,
            language="en-IN",
        )
        metrics = compute_extraction_completeness(extracted=extracted, expected=expected)
        metrics["latency_ms"] = usage.latency_ms
        metrics["adapter_status"] = usage.status
        metrics["error_code"] = usage.error_code
        live_results[pack_id] = metrics

    return {
        "mode": "live_doc_ai",
        "packs": live_results,
        "malformed_downgrade_gate": verify_malformed_downgrade_gate(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Document AI extraction completeness.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run against live Sarvam Document AI using synthetic PDF packs.",
    )
    args = parser.parse_args()
    report = asyncio.run(run_live_evaluation()) if args.live else run_offline_evaluation()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
