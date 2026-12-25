"""Deterministic recurring debit / UPI AutoPay observation detector."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import re
from statistics import median

from backend.engine.money import paise_to_rupees_str
from backend.engine.sip_calculator import calculate_illustrative_sip
from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import (
    AuditFinding,
    DeterministicCalculation,
    RegulatoryReference,
)
from backend.schemas.common import Provenance, VerificationStatus
from backend.schemas.extraction import BankTransactionRow, ExtractedDocument

RECURRENCE_RULE_VERSION = "recurrence_v1.0"

_CHANNEL_PREFIX_RE = re.compile(
    r"^(?:upi|imps|neft|nach|ach|autopay|si|pos|ecom|bil|ach-dr|upi-mandate)\b[\s/\-:]*",
    re.IGNORECASE,
)
_HANDLE_RE = re.compile(r"@[a-z0-9._-]+", re.IGNORECASE)
_DIGITS_RE = re.compile(r"\b\d{3,}\b")
_REF_TOKEN_RE = re.compile(r"\b(?:ref|txn|utr|mandate|id)[a-z0-9]*\d+[a-z0-9]*\b", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")

_CADENCE_WINDOWS: tuple[tuple[str, int, int, int], ...] = (
    ("monthly", 26, 35, 12),
    ("quarterly", 85, 96, 4),
    ("annual", 355, 375, 1),
)


def normalize_merchant(description: str) -> str:
    """Deterministically normalize noisy Indian bank/UPI narration strings."""
    text = sanitize_text_for_storage(description).lower().strip()
    # Strip repeated channel prefixes such as "UPI/AUTOPAY/..."
    for _ in range(3):
        updated = _CHANNEL_PREFIX_RE.sub("", text).strip()
        if updated == text:
            break
        text = updated
    text = _HANDLE_RE.sub(" ", text)
    text = _REF_TOKEN_RE.sub(" ", text)
    text = _DIGITS_RE.sub(" ", text)
    text = text.replace("/", " ").replace("-", " ").replace("_", " ").replace(".", " ")
    text = _NON_ALNUM_RE.sub(" ", text)
    text = _MULTI_SPACE_RE.sub(" ", text).strip()
    return text or "unknown_merchant"


def _classify_cadence(median_days: float) -> tuple[str, int] | None:
    for label, min_days, max_days, cycles_per_year in _CADENCE_WINDOWS:
        if min_days <= median_days <= max_days:
            return label, cycles_per_year
    return None


def _amounts_within_tolerance(amounts: list[int]) -> bool:
    latest = amounts[-1]
    tolerance = max(500, int((Decimal(latest) * Decimal("0.05")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
    return all(abs(amt - latest) <= tolerance for amt in amounts)


def _stable_finding_id(merchant_key: str, cadence: str, cycle_paise: int) -> str:
    digest = hashlib.sha256(f"{merchant_key}|{cadence}|{cycle_paise}".encode("utf-8")).hexdigest()[:10]
    return f"autopay-{cadence}-{digest}"


def detect_recurring_debits(doc: ExtractedDocument) -> list[AuditFinding]:
    """Identify recurring debit patterns deterministically from extracted transactions."""
    if doc.extraction_status == "failed" or not doc.transactions:
        return []

    dated_by_merchant: dict[str, list[BankTransactionRow]] = defaultdict(list)
    undated_merchants: set[str] = set()
    seen_exact: set[tuple[str, int, str]] = set()
    duplicate_suppressed_merchants: set[str] = set()

    for row in doc.transactions:
        if row.direction != "debit" or row.amount_paise <= 0:
            continue
        merchant_key = normalize_merchant(row.description_redacted)
        if row.txn_date is None:
            undated_merchants.add(merchant_key)
            continue
        dedup_key = (row.txn_date.isoformat(), row.amount_paise, merchant_key)
        if dedup_key in seen_exact:
            duplicate_suppressed_merchants.add(merchant_key)
            continue
        seen_exact.add(dedup_key)
        dated_by_merchant[merchant_key].append(row)

    findings: list[AuditFinding] = []
    for merchant_key in sorted(dated_by_merchant.keys()):
        rows = sorted(dated_by_merchant[merchant_key], key=lambda r: r.txn_date)  # type: ignore[arg-type]
        if len(rows) < 2:
            continue

        day_gaps = [
            (rows[idx].txn_date - rows[idx - 1].txn_date).days  # type: ignore[operator]
            for idx in range(1, len(rows))
        ]
        # Ignore same-day zero-day gaps between different amounts when computing cadence
        positive_gaps = [gap for gap in day_gaps if gap > 0]
        if not positive_gaps:
            continue

        median_gap = float(median(positive_gaps))
        cadence_match = _classify_cadence(median_gap)
        if cadence_match is None:
            continue

        cadence_label, cycles_per_year = cadence_match
        amounts = [r.amount_paise for r in rows]
        amount_consistent = _amounts_within_tolerance(amounts)
        cycle_paise = amounts[-1]
        annualised_paise = cycle_paise * cycles_per_year
        monthly_equiv_paise = int(
            (Decimal(annualised_paise) / Decimal(12)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        sip_projection = calculate_illustrative_sip(monthly_equiv_paise)

        # Quality & evidence honesty gates: statement-only recurring patterns never become "confirmed".
        has_missing_dates = merchant_key in undated_merchants
        if doc.extraction_status == "partial" or not amount_consistent or has_missing_dates:
            verification_status: VerificationStatus = "unverified"
        else:
            verification_status = "probable"

        assumptions = [
            "Statement-derived recurrence pattern only; does not prove whether a mandate is unauthorized or forgotten.",
            "Annualised estimate assumes the latest observed debit continues unchanged for 12 months.",
            sip_projection.assumption_note,
        ]
        if not amount_consistent:
            assumptions.append("Observed debit amounts varied by more than 5% across cycles; marked unverified.")
        if has_missing_dates:
            assumptions.append("One or more matching transactions lacked parseable dates and were excluded from cadence math.")
        if merchant_key in duplicate_suppressed_merchants:
            assumptions.append("Exact same-day duplicate transaction lines were suppressed before counting occurrences.")
        if doc.extraction_status == "partial":
            assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

        evidence = [
            Provenance(
                page_no=r.provenance.page_no,
                row_index=r.provenance.row_index,
                raw_text_redacted=sanitize_text_for_storage(r.provenance.raw_text_redacted),
            )
            for r in rows
        ]

        display_name = merchant_key.title()
        findings.append(
            AuditFinding(
                finding_id=_stable_finding_id(merchant_key, cadence_label, cycle_paise),
                category="upi_autopay",
                title=f"Recurring {cadence_label} debit: {display_name}",
                verification_status=verification_status,
                observed_evidence=evidence,
                extraction_status=doc.extraction_status,
                deterministic_calc=DeterministicCalculation(
                    rule_id="recurring_debit_cadence",
                    rule_version=RECURRENCE_RULE_VERSION,
                    inputs={
                        "normalized_merchant": merchant_key,
                        "occurrence_count": len(rows),
                        "day_gaps": positive_gaps,
                        "median_gap_days": int(round(median_gap)),
                        "cadence": cadence_label,
                        "cycle_amount_paise": cycle_paise,
                        "cycles_per_year": cycles_per_year,
                        "monthly_equivalent_paise": monthly_equiv_paise,
                    },
                    one_time_observed_paise=None,
                    recurring_cycle_paise=cycle_paise,
                    annualised_estimate_paise=annualised_paise,
                    illustrative_sip_10yr_paise=sip_projection.projected_value_paise,
                    sip_assumption_note=sip_projection.assumption_note,
                    explanation=(
                        f"Observed {len(rows)} {cadence_label} debits to '{display_name}' "
                        f"(median gap {int(round(median_gap))} days, latest {paise_to_rupees_str(cycle_paise)}/cycle, "
                        f"annualised estimate {paise_to_rupees_str(annualised_paise)}/yr)."
                    ),
                ),
                prism_triage=None,
                guidance_draft=None,
                regulatory_basis=RegulatoryReference(
                    source_key=None,
                    verification_status="not_applicable",
                    summary=(
                        "Recurring statement rows alone do not establish mandate status or "
                        "pre-debit notice compliance."
                    ),
                    effective_date=None,
                ),
                assumptions_and_limitations=assumptions,
            )
        )

    return findings
