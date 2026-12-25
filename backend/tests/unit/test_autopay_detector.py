"""Unit tests for deterministic recurrence detection edge cases."""

from datetime import date

from backend.engine.autopay_detector import (
    RECURRENCE_RULE_VERSION,
    detect_recurring_debits,
    normalize_merchant,
)
from backend.schemas.common import Provenance
from backend.schemas.extraction import BankTransactionRow, ExtractedDocument


def _tx(
    txn_date: date | None,
    desc: str,
    amount_paise: int,
    *,
    direction: str = "debit",
    row_index: int = 0,
) -> BankTransactionRow:
    return BankTransactionRow(
        txn_date=txn_date,
        description_redacted=desc,
        amount_paise=amount_paise,
        direction=direction,  # type: ignore[arg-type]
        provenance=Provenance(page_no=1, row_index=row_index, raw_text_redacted=desc),
    )


def test_merchant_normalization_strips_upi_refs_and_handles():
    assert normalize_merchant("UPI/NETFLIX COM/412345@okicici") == "netflix com"
    assert normalize_merchant("AUTOPAY/NETFLIX.COM/998877@ybl") == "netflix com"
    assert normalize_merchant("IMPS-JioFiber-TXN987654") == "jiofiber"


def test_monthly_recurrence_handles_28_to_32_day_shifts_and_duplicates():
    doc = ExtractedDocument(
        doc_type="bank_statement",
        extraction_status="validated",
        transactions=[
            _tx(date(2026, 1, 31), "UPI/NETFLIX.COM/112233@okicici", 49900, row_index=1),
            # Exact duplicate row on same date must not count as extra occurrence
            _tx(date(2026, 1, 31), "UPI/NETFLIX.COM/112233@okicici", 49900, row_index=2),
            # 28-day shift (Feb) + 32-day weekend shift (Mar -> Apr)
            _tx(date(2026, 2, 28), "AUTOPAY/NETFLIX COM/556677@ybl", 49900, row_index=3),
            _tx(date(2026, 4, 1), "UPI/NETFLIX COM/889900@hdfcbank", 49900, row_index=4),
            # Non-recurring one-off purchase
            _tx(date(2026, 3, 10), "UPI/SWIGGY/334455@okaxis", 32000, row_index=5),
            # Credit refund should not be treated as recurring debit
            _tx(date(2026, 2, 5), "UPI/NETFLIX.COM/112299@okicici", 49900, direction="credit", row_index=6),
        ],
    )

    findings = detect_recurring_debits(doc)
    assert len(findings) == 1
    f = findings[0]
    assert f.verification_status == "probable"
    assert f.deterministic_calc.rule_version == RECURRENCE_RULE_VERSION
    assert f.deterministic_calc.one_time_observed_paise is None
    assert f.deterministic_calc.recurring_cycle_paise == 49900
    assert f.deterministic_calc.annualised_estimate_paise == 598800
    assert f.deterministic_calc.inputs["occurrence_count"] == 3
    assert f.regulatory_basis.source_key is None
    assert f.regulatory_basis.verification_status == "not_applicable"
    assert any("duplicate" in note.lower() for note in f.assumptions_and_limitations)

    # Bit-for-bit reproducibility check
    assert detect_recurring_debits(doc) == findings


def test_partial_or_failed_extraction_never_produces_confirmed_or_probable():
    failed_doc = ExtractedDocument(
        doc_type="bank_statement",
        extraction_status="failed",
        transactions=[
            _tx(date(2026, 1, 5), "UPI/OTT/1111", 29900, row_index=1),
            _tx(date(2026, 2, 5), "UPI/OTT/2222", 29900, row_index=2),
        ],
    )
    assert detect_recurring_debits(failed_doc) == []

    partial_doc = ExtractedDocument(
        doc_type="bank_statement",
        extraction_status="partial",
        transactions=[
            _tx(date(2026, 1, 5), "UPI/OTT/1111", 29900, row_index=1),
            _tx(date(2026, 2, 5), "UPI/OTT/2222", 29900, row_index=2),
            _tx(None, "UPI/OTT/3333", 29900, row_index=3),
        ],
    )
    findings = detect_recurring_debits(partial_doc)
    assert len(findings) == 1
    assert findings[0].verification_status == "unverified"
