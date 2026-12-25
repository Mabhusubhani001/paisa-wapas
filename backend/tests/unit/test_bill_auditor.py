"""Unit tests for deterministic bill arithmetic, GST, rounding tolerance, and duplicate checks."""

from decimal import Decimal

from backend.engine.bill_auditor import BILL_MATH_RULE_VERSION, audit_bill_arithmetic
from backend.schemas.common import Provenance
from backend.schemas.extraction import ExtractedDocument, InvoiceLineItem


def _item(
    name: str,
    qty: str,
    unit_paise: int,
    total_paise: int,
    *,
    tax_paise: int | None = None,
    row_index: int = 0,
) -> InvoiceLineItem:
    return InvoiceLineItem(
        item_name=name,
        quantity=Decimal(qty),
        unit_price_paise=unit_paise,
        tax_paise=tax_paise,
        line_total_paise=total_paise,
        provenance=Provenance(page_no=1, row_index=row_index, raw_text_redacted=name),
    )


def test_line_math_mismatch_and_grand_total_discrepancy():
    doc = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="validated",
        declared_tax_paise=0,
        declared_grand_total_paise=85000,
        line_items=[
            # 2 * 120.00 = 240.00, billed 290.00 (+50.00)
            _item("Basmati Rice 1kg", "2", 12000, 29000, row_index=0),
            # 1 * 450.00 + 22.50 GST = 472.50, billed 472.50 (exact)
            _item("Mustard Oil 1L", "1", 45000, 47250, tax_paise=2250, row_index=1),
        ],
    )
    # lines_sum = 29000 + 47250 = 76250; declared = 85000 (+8750 grand total discrepancy)
    findings = audit_bill_arithmetic(doc)
    assert len(findings) == 2

    line_f = findings[0]
    assert line_f.category == "bill_overcharge"
    assert line_f.verification_status == "confirmed"
    assert line_f.deterministic_calc.rule_version == BILL_MATH_RULE_VERSION
    assert line_f.deterministic_calc.one_time_observed_paise == 5000

    total_f = findings[1]
    assert total_f.verification_status == "confirmed"
    assert total_f.deterministic_calc.one_time_observed_paise == 8750


def test_rounding_tolerance_ignores_normal_invoice_rounding():
    doc = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="validated",
        declared_tax_paise=1800,
        # 10000 + 1800 = 11800; rounded to 11850 (+50 paise <= 100 paise tolerance)
        declared_grand_total_paise=11850,
        line_items=[_item("Cooking Oil", "1", 10000, 10000, row_index=0)],
    )
    assert audit_bill_arithmetic(doc) == []


def test_duplicate_line_item_is_probable_and_partial_caps_at_unverified():
    dup_doc = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="validated",
        line_items=[
            _item("Toor Dal 1kg", "1", 16500, 16500, row_index=0),
            _item("Toor Dal 1kg", "1", 16500, 16500, row_index=1),
        ],
    )
    dup_findings = audit_bill_arithmetic(dup_doc)
    assert len(dup_findings) == 1
    assert dup_findings[0].verification_status == "probable"
    assert dup_findings[0].deterministic_calc.one_time_observed_paise == 16500

    partial_doc = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="partial",
        line_items=[_item("Sugar 1kg", "2", 4500, 12000, row_index=0)],
    )
    partial_findings = audit_bill_arithmetic(partial_doc)
    assert len(partial_findings) == 1
    assert partial_findings[0].verification_status == "unverified"

    failed_doc = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="failed",
        line_items=[_item("Sugar 1kg", "2", 4500, 12000, row_index=0)],
    )
    assert audit_bill_arithmetic(failed_doc) == []


def test_rate_exceeds_mrp_and_discount_aware_grand_total():
    doc = ExtractedDocument(
        doc_type="kirana_bill",
        extraction_status="validated",
        declared_discount_paise=27965,
        declared_grand_total_paise=539800,
        line_items=[
            InvoiceLineItem(
                item_name="RENAL N 70G CANDIOLI",
                quantity=Decimal("1"),
                mrp_paise=259000,
                unit_price_paise=268000,
                line_total_paise=268000,
                provenance=Provenance(page_no=1, row_index=0, raw_text_redacted="RENAL N 70G"),
            ),
            _item("ET LIV FORTE 100ML", "1", 59900, 59900, row_index=1),
            _item("SWEAT SHIRT XS", "1", 79900, 79900, row_index=2),
            _item("CK-RENO CANINE 60 TAB", "1", 160000, 160000, row_index=3),
        ],
    )
    # Sum of line totals = 567800; minus discount 27965 = 539835; declared 539800 (within tolerance)
    # Only finding should be Rate > MRP (+9000 paise = +Rs 90.00)!
    findings = audit_bill_arithmetic(doc)
    assert len(findings) == 1
    assert findings[0].deterministic_calc.rule_id == "rate_exceeds_mrp"
    assert findings[0].verification_status == "confirmed"
    assert findings[0].deterministic_calc.one_time_observed_paise == 9000
