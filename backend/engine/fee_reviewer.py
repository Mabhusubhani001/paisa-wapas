"""Deterministic statement fee & card charge reviewer (strictly non-accusatory)."""

import hashlib
import re

from backend.engine.money import paise_to_rupees_str
from backend.engine.regulatory import resolve_regulatory_reference
from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import AuditFinding, DeterministicCalculation
from backend.schemas.common import Provenance
from backend.schemas.extraction import ExtractedDocument

FEE_REVIEW_RULE_VERSION = "fee_review_v1.0"

_SMS_FEE_RE = re.compile(r"\b(?:sms|alert)\b.*\b(?:chg|chrg|charge|fee)s?\b", re.IGNORECASE)
_CC_PENAL_RE = re.compile(
    r"\b(?:late\s*pay(?:ment)?|penal|overdue|over[\s-]*limit)\b.*\b(?:chg|chrg|charge|fee)s?\b",
    re.IGNORECASE,
)
_GENERAL_FEE_RE = re.compile(
    r"\b(?:amc|annual\s*(?:fee|maint(?:enance)?)|min(?:imum)?\s*bal(?:ance)?|non[\s-]*maint(?:enance)?|mab\s*chg)\b",
    re.IGNORECASE,
)


def _stable_id(key: str) -> str:
    return f"fee-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:10]}"


def review_statement_fees(doc: ExtractedDocument) -> list[AuditFinding]:
    """Surface bank/card fee rows as reviewable observations without claiming illegality."""
    if doc.extraction_status == "failed" or not doc.transactions:
        return []

    findings: list[AuditFinding] = []
    for idx, row in enumerate(doc.transactions):
        if row.direction != "debit" or row.amount_paise <= 0:
            continue

        desc = sanitize_text_for_storage(row.description_redacted)
        source_key: str | None = None
        fee_label = ""
        assumptions: list[str] = []

        if _SMS_FEE_RE.search(desc):
            source_key = "rbi_sms_alert_charges"
            fee_label = "SMS alert fee observation"
            assumptions = [
                "Banks apply account-tier tariff schedules; a statement fee line alone does not establish a regulatory breach.",
                "Review against your account variant's schedule of charges (many salary/premium tiers waive SMS fees).",
            ]
        elif doc.doc_type == "credit_card_bill" and _CC_PENAL_RE.search(desc):
            source_key = "rbi_credit_card_past_due_3day"
            fee_label = "Credit card late / penal fee observation"
            assumptions = [
                "Verify original due date and post-due payment timing against your card statement.",
                "RBI's 3-day past-due CIC reporting/penal threshold is NOT a 3-day extension of the interest-free credit period.",
            ]
        elif _GENERAL_FEE_RE.search(desc):
            source_key = None
            fee_label = "Account maintenance / minimum balance fee observation"
            assumptions = [
                "Contractual tariff charge; check whether average balance conditions or fee waiver eligibility apply.",
            ]
        else:
            continue

        if doc.extraction_status == "partial":
            assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

        reg_ref = resolve_regulatory_reference(source_key, transaction_date=row.txn_date)
        findings.append(
            AuditFinding(
                finding_id=_stable_id(f"{idx}|{desc}|{row.amount_paise}"),
                category="fee_review",
                title=f"{fee_label}: {desc}",
                verification_status="unverified",
                observed_evidence=[
                    Provenance(
                        page_no=row.provenance.page_no,
                        row_index=row.provenance.row_index,
                        raw_text_redacted=sanitize_text_for_storage(row.provenance.raw_text_redacted),
                    )
                ],
                extraction_status=doc.extraction_status,
                deterministic_calc=DeterministicCalculation(
                    rule_id="statement_fee_observation",
                    rule_version=FEE_REVIEW_RULE_VERSION,
                    inputs={
                        "description": desc,
                        "amount_paise": row.amount_paise,
                        "txn_date": row.txn_date.isoformat() if row.txn_date else None,
                    },
                    one_time_observed_paise=row.amount_paise,
                    recurring_cycle_paise=None,
                    annualised_estimate_paise=None,
                    illustrative_sip_10yr_paise=None,
                    sip_assumption_note=None,
                    explanation=(
                        f"Observed fee debit of {paise_to_rupees_str(row.amount_paise)} "
                        f"('{desc}'). Marked unverified for tariff review against bank/card terms."
                    ),
                ),
                prism_triage=None,
                guidance_draft=None,
                regulatory_basis=reg_ref,
                assumptions_and_limitations=assumptions,
            )
        )

    return findings
