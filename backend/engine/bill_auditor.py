"""Deterministic bill arithmetic, duplicate-line, and GST/total validator."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import re

from backend.engine.money import paise_to_rupees_str, sum_paise
from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import (
    AuditFinding,
    DeterministicCalculation,
    RegulatoryReference,
)
from backend.schemas.common import Provenance, VerificationStatus
from backend.schemas.extraction import ExtractedDocument, InvoiceLineItem

BILL_MATH_RULE_VERSION = "bill_math_v1.0"
LINE_ROUNDING_TOLERANCE_PAISE = 2
INVOICE_ROUNDING_TOLERANCE_PAISE = 100  # Rs 1.00 tolerance for standard bill rounding

_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_item_name(name: str) -> str:
    return _WHITESPACE_RE.sub(" ", sanitize_text_for_storage(name).lower()).strip()


def _stable_id(prefix: str, key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}-{digest}"


def _clean_provenance(item: InvoiceLineItem) -> Provenance:
    return Provenance(
        page_no=item.provenance.page_no,
        row_index=item.provenance.row_index,
        raw_text_redacted=sanitize_text_for_storage(item.provenance.raw_text_redacted),
    )


def audit_bill_arithmetic(doc: ExtractedDocument) -> list[AuditFinding]:
    """Verify line-item math, duplicate lines, and grand-total addition deterministically."""
    if doc.extraction_status == "failed" or not doc.line_items:
        return []

    findings: list[AuditFinding] = []
    is_partial = doc.extraction_status == "partial"

    # 0. Printed MRP overcharge check: rate > printed MRP
    for idx, item in enumerate(doc.line_items):
        if (
            item.mrp_paise is None
            or item.mrp_paise <= 0
            or item.unit_price_paise is None
            or item.unit_price_paise <= item.mrp_paise
        ):
            continue
        qty = item.quantity if (item.quantity is not None and item.quantity > 0) else Decimal(1)
        overcharge_paise = int(
            (Decimal(item.unit_price_paise - item.mrp_paise) * qty).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        mrp_status: VerificationStatus = "unverified" if is_partial else "confirmed"
        clean_name = sanitize_text_for_storage(item.item_name)
        assumptions = [
            "Comparison assumes printed MRP and billed Rate columns were accurately extracted.",
            "Confirm whether any invoice-level discount offsets the billed rate before disputing.",
        ]
        if is_partial:
            assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

        findings.append(
            AuditFinding(
                finding_id=_stable_id(
                    "bill-mrp",
                    f"{idx}|{clean_name}|{item.unit_price_paise}|{item.mrp_paise}",
                ),
                category="bill_overcharge",
                title=f"Billed rate exceeds printed MRP: {clean_name}",
                verification_status=mrp_status,
                observed_evidence=[_clean_provenance(item)],
                extraction_status=doc.extraction_status,
                deterministic_calc=DeterministicCalculation(
                    rule_id="rate_exceeds_mrp",
                    rule_version=BILL_MATH_RULE_VERSION,
                    inputs={
                        "item_name": clean_name,
                        "quantity": str(qty),
                        "mrp_paise": item.mrp_paise,
                        "billed_rate_paise": item.unit_price_paise,
                    },
                    one_time_observed_paise=overcharge_paise,
                    recurring_cycle_paise=None,
                    annualised_estimate_paise=None,
                    illustrative_sip_10yr_paise=None,
                    sip_assumption_note=None,
                    explanation=(
                        f"'{clean_name}': billed at {paise_to_rupees_str(item.unit_price_paise)}/unit "
                        f"against printed MRP {paise_to_rupees_str(item.mrp_paise)}/unit "
                        f"(+{paise_to_rupees_str(overcharge_paise)} above MRP across qty {qty})."
                    ),
                ),
                prism_triage=None,
                guidance_draft=None,
                regulatory_basis=RegulatoryReference(
                    source_key=None,
                    verification_status="not_applicable",
                    summary="Printed MRP vs. billed rate comparison on the uploaded invoice.",
                    effective_date=None,
                ),
                assumptions_and_limitations=assumptions,
            )
        )

    # 1. Per-line arithmetic check: qty * unit_price + tax == line_total
    for idx, item in enumerate(doc.line_items):
        if (
            item.quantity is None
            or item.quantity <= 0
            or item.unit_price_paise is None
            or item.line_total_paise is None
        ):
            continue

        expected_base = int(
            (item.quantity * Decimal(item.unit_price_paise)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        tax_paise = item.tax_paise or 0
        expected_total = expected_base + tax_paise
        diff = item.line_total_paise - expected_total

        if diff > LINE_ROUNDING_TOLERANCE_PAISE:
            status: VerificationStatus = "unverified" if is_partial else "confirmed"
            clean_name = sanitize_text_for_storage(item.item_name)
            assumptions = [
                "Comparison assumes printed quantity, unit price, and line tax were accurately extracted.",
                "Line rounding tolerance of ±2 paise applied.",
            ]
            if is_partial:
                assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

            findings.append(
                AuditFinding(
                    finding_id=_stable_id(
                        "bill-line",
                        f"{idx}|{clean_name}|{item.line_total_paise}|{expected_total}",
                    ),
                    category="bill_overcharge",
                    title=f"Line arithmetic mismatch: {clean_name}",
                    verification_status=status,
                    observed_evidence=[_clean_provenance(item)],
                    extraction_status=doc.extraction_status,
                    deterministic_calc=DeterministicCalculation(
                        rule_id="line_item_arithmetic",
                        rule_version=BILL_MATH_RULE_VERSION,
                        inputs={
                            "item_name": clean_name,
                            "quantity": str(item.quantity),
                            "unit_price_paise": item.unit_price_paise,
                            "tax_paise": tax_paise,
                            "expected_total_paise": expected_total,
                            "billed_line_total_paise": item.line_total_paise,
                            "tolerance_paise": LINE_ROUNDING_TOLERANCE_PAISE,
                        },
                        one_time_observed_paise=diff,
                        recurring_cycle_paise=None,
                        annualised_estimate_paise=None,
                        illustrative_sip_10yr_paise=None,
                        sip_assumption_note=None,
                        explanation=(
                            f"'{clean_name}': {item.quantity} × {paise_to_rupees_str(item.unit_price_paise)}"
                            + (f" + {paise_to_rupees_str(tax_paise)} tax" if tax_paise else "")
                            + f" = {paise_to_rupees_str(expected_total)}, but bill charged "
                            f"{paise_to_rupees_str(item.line_total_paise)} "
                            f"(+{paise_to_rupees_str(diff)} discrepancy)."
                        ),
                    ),
                    prism_triage=None,
                    guidance_draft=None,
                    regulatory_basis=RegulatoryReference(
                        source_key=None,
                        verification_status="not_applicable",
                        summary="Arithmetic verification of printed invoice values; verify physically against store receipt.",
                        effective_date=None,
                    ),
                    assumptions_and_limitations=assumptions,
                )
            )

    # 2. Exact duplicate line-item check (conservative: probable, never confirmed fraud)
    groups: dict[tuple[str, str, int | None, int | None], list[InvoiceLineItem]] = defaultdict(list)
    for item in doc.line_items:
        key = (
            _normalize_item_name(item.item_name),
            str(item.quantity) if item.quantity is not None else "none",
            item.unit_price_paise,
            item.line_total_paise,
        )
        groups[key].append(item)

    for key in sorted(groups.keys()):
        items = groups[key]
        if len(items) < 2:
            continue
        unit_line_total = items[0].line_total_paise
        if unit_line_total is None or unit_line_total <= 0:
            continue
        extra_count = len(items) - 1
        duplicate_amount = unit_line_total * extra_count
        clean_name = sanitize_text_for_storage(items[0].item_name)
        dup_status: VerificationStatus = "unverified" if is_partial else "probable"
        assumptions = [
            "Identical line items can reflect legitimately buying two separate packs; confirm quantity before disputing.",
        ]
        if is_partial:
            assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

        findings.append(
            AuditFinding(
                finding_id=_stable_id("bill-dup", f"{key[0]}|{len(items)}|{unit_line_total}"),
                category="bill_overcharge",
                title=f"Possible duplicate line item: {clean_name} (×{len(items)})",
                verification_status=dup_status,
                observed_evidence=[_clean_provenance(i) for i in items],
                extraction_status=doc.extraction_status,
                deterministic_calc=DeterministicCalculation(
                    rule_id="duplicate_line_item",
                    rule_version=BILL_MATH_RULE_VERSION,
                    inputs={
                        "item_name": clean_name,
                        "occurrences": len(items),
                        "line_total_paise": unit_line_total,
                    },
                    one_time_observed_paise=duplicate_amount,
                    recurring_cycle_paise=None,
                    annualised_estimate_paise=None,
                    illustrative_sip_10yr_paise=None,
                    sip_assumption_note=None,
                    explanation=(
                        f"'{clean_name}' appears {len(items)} times with identical quantity and "
                        f"total {paise_to_rupees_str(unit_line_total)} ({paise_to_rupees_str(duplicate_amount)} across extra line(s))."
                    ),
                ),
                prism_triage=None,
                guidance_draft=None,
                regulatory_basis=RegulatoryReference(
                    source_key=None,
                    verification_status="not_applicable",
                    summary="Invoice pattern observation only; verify item count against physical goods received.",
                    effective_date=None,
                ),
                assumptions_and_limitations=assumptions,
            )
        )

    # 3. Grand-total addition check (only if every line item has a line_total_paise)
    if doc.declared_grand_total_paise is not None and all(
        item.line_total_paise is not None for item in doc.line_items
    ):
        lines_sum = sum_paise(item.line_total_paise or 0 for item in doc.line_items)
        has_line_tax = any((item.tax_paise or 0) > 0 for item in doc.line_items)
        invoice_tax = 0 if has_line_tax else (doc.declared_tax_paise or 0)
        discount = doc.declared_discount_paise or 0
        expected_grand = lines_sum + invoice_tax - discount
        grand_diff = doc.declared_grand_total_paise - expected_grand

        if grand_diff > INVOICE_ROUNDING_TOLERANCE_PAISE:
            total_status: VerificationStatus = "unverified" if is_partial else "confirmed"
            assumptions = [
                f"Invoice-level rounding tolerance of ±{paise_to_rupees_str(INVOICE_ROUNDING_TOLERANCE_PAISE)} applied.",
                "Addition check assumes no omitted bill rows, delivery charges, or carry-forward balances.",
            ]
            if is_partial:
                assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

            findings.append(
                AuditFinding(
                    finding_id=_stable_id(
                        "bill-total",
                        f"{doc.declared_grand_total_paise}|{expected_grand}",
                    ),
                    category="bill_overcharge",
                    title="Invoice grand total exceeds sum of line items",
                    verification_status=total_status,
                    observed_evidence=[_clean_provenance(i) for i in doc.line_items[:5]],
                    extraction_status=doc.extraction_status,
                    deterministic_calc=DeterministicCalculation(
                        rule_id="invoice_grand_total",
                        rule_version=BILL_MATH_RULE_VERSION,
                        inputs={
                            "lines_sum_paise": lines_sum,
                            "invoice_level_tax_paise": invoice_tax,
                            "declared_discount_paise": discount,
                            "expected_grand_total_paise": expected_grand,
                            "declared_grand_total_paise": doc.declared_grand_total_paise,
                            "tolerance_paise": INVOICE_ROUNDING_TOLERANCE_PAISE,
                        },
                        one_time_observed_paise=grand_diff,
                        recurring_cycle_paise=None,
                        annualised_estimate_paise=None,
                        illustrative_sip_10yr_paise=None,
                        sip_assumption_note=None,
                        explanation=(
                            f"Line items (+ tax) sum to {paise_to_rupees_str(expected_grand)}, "
                            f"while declared grand total is {paise_to_rupees_str(doc.declared_grand_total_paise)} "
                            f"(+{paise_to_rupees_str(grand_diff)} difference)."
                        ),
                    ),
                    prism_triage=None,
                    guidance_draft=None,
                    regulatory_basis=RegulatoryReference(
                        source_key=None,
                        verification_status="not_applicable",
                        summary="Arithmetic addition check across extracted bill rows.",
                        effective_date=None,
                    ),
                    assumptions_and_limitations=assumptions,
                )
            )

    return findings
