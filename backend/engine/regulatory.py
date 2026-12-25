"""In-code regulatory registry enforcing verification status and effective dates."""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from backend.schemas.audit import RegulatoryReference


@dataclass(frozen=True)
class RegulatoryRuleEntry:
    """Mirrors a single entry in docs/regulatory_sources.md."""

    source_key: str
    title: str
    circular_ref: str
    source_url: str
    verification_status: Literal["verified", "unresolved"]
    effective_date: date | None
    summary: str


REGULATORY_REGISTRY: dict[str, RegulatoryRuleEntry] = {
    "rbi_emandate_afa": RegulatoryRuleEntry(
        source_key="rbi_emandate_afa",
        title="RBI E-Mandate AFA & 24-Hour Pre-Debit Notification Framework",
        circular_ref="CO.DPSS.POLC.No.S-518/02.14.003/2022-23",
        source_url="https://www.rbi.org.in/",
        verification_status="verified",
        effective_date=date(2022, 6, 16),
        summary=(
            "Recurring transactions up to Rs 15,000 (Rs 1,00,000 for MF, insurance, and credit card bills) "
            "may run without per-cycle AFA after one-time AFA registration and 24-hour pre-debit notice; "
            "statement rows alone do not prove mandate or notice compliance."
        ),
    ),
    "rbi_emandate_2026_consolidated": RegulatoryRuleEntry(
        source_key="rbi_emandate_2026_consolidated",
        title="Digital Payments – E-mandate Framework, 2026",
        circular_ref="Pending serial number inspection",
        source_url="https://www.rbi.org.in/",
        verification_status="unresolved",
        effective_date=None,
        summary="Consolidated 2026 Master Direction effective clause pending direct inspection.",
    ),
    "rbi_credit_card_past_due_3day": RegulatoryRuleEntry(
        source_key="rbi_credit_card_past_due_3day",
        title="RBI Credit Card 3-Day Past-Due CIC Reporting & Penal Charge Rule",
        circular_ref="RBI/2023-24/132 (DOR.RAUG.AUT.REC.No.81/24.01.041/2023-24)",
        source_url="https://www.rbi.org.in/",
        verification_status="verified",
        effective_date=date(2024, 3, 7),
        summary=(
            "Issuers must not report a card as past due to CICs or levy penal charges unless past due "
            "for more than 3 days (computed from the original due date on remaining unpaid balance). "
            "This is NOT an extension of the interest-free credit period."
        ),
    ),
    "rbi_sms_alert_charges": RegulatoryRuleEntry(
        source_key="rbi_sms_alert_charges",
        title="RBI SMS Alert Charges Based on Actual Usage",
        circular_ref="RBI/2013-14/381 (DBOD.No.Dir.BC.67/13.10.00/2013-14)",
        source_url="https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=8597&Mode=0",
        verification_status="unresolved",
        effective_date=date(2013, 11, 26),
        summary=(
            "Current consolidated binding status unverified; bank SMS/AMC charges must only be "
            "surfaced as reviewable tariff observations, never as statutory breaches."
        ),
    ),
    "npci_upi_autopay": RegulatoryRuleEntry(
        source_key="npci_upi_autopay",
        title="NPCI UPI AutoPay Mandate Lifecycle",
        circular_ref="NPCI UPI AutoPay operating guidelines (circular ID unresolved)",
        source_url="https://www.npci.org.in/",
        verification_status="unresolved",
        effective_date=None,
        summary="Exact NPCI circular reference and effective date pending primary PDF inspection.",
    ),
    "nppa_dpco_2013": RegulatoryRuleEntry(
        source_key="nppa_dpco_2013",
        title="Drugs (Prices Control) Order, 2013 (DPCO)",
        circular_ref="DPCO, 2013 (exact Gazette notification date unresolved)",
        source_url="https://nppaindia.nic.in/",
        verification_status="unresolved",
        effective_date=None,
        summary="Scheduled ceiling price verification pending direct Gazette/NLEM pack mapping.",
    ),
    "pmbjp_jan_aushadhi": RegulatoryRuleEntry(
        source_key="pmbjp_jan_aushadhi",
        title="PMBJP Jan Aushadhi Official Product & MRP Reference",
        circular_ref="PMBI Product & MRP Catalog",
        source_url="https://www.janaushadhi.gov.in/product.aspx",
        verification_status="verified",
        effective_date=date(2013, 1, 1),
        summary=(
            "Official Jan Aushadhi MRP catalog for informational generic unit-price comparisons "
            "(subject to strict 6-attribute alignment and doctor/pharmacist consultation)."
        ),
    ),
}


def resolve_regulatory_reference(
    source_key: str | None,
    *,
    transaction_date: date | None,
) -> RegulatoryReference:
    """Return a RegulatoryReference only when verified and transaction_date >= effective_date."""
    if not source_key:
        return RegulatoryReference(
            source_key=None,
            verification_status="not_applicable",
            summary=None,
            effective_date=None,
        )

    entry = REGULATORY_REGISTRY.get(source_key)
    if entry is None or entry.verification_status != "verified" or entry.effective_date is None:
        return RegulatoryReference(
            source_key=source_key,
            verification_status="unresolved",
            summary=(
                "Regulatory basis is marked UNRESOLVED in docs/regulatory_sources.md and is not "
                "applied as established law."
            ),
            effective_date=entry.effective_date if entry else None,
        )

    if transaction_date is None:
        return RegulatoryReference(
            source_key=source_key,
            verification_status="unresolved",
            summary=(
                f"Cannot verify applicability of {entry.circular_ref} (effective "
                f"{entry.effective_date.isoformat()}) because transaction date is missing."
            ),
            effective_date=entry.effective_date,
        )

    if transaction_date < entry.effective_date:
        return RegulatoryReference(
            source_key=source_key,
            verification_status="not_applicable",
            summary=(
                f"{entry.circular_ref} took effect on {entry.effective_date.isoformat()} and does "
                f"not apply retroactively to transactions dated {transaction_date.isoformat()}."
            ),
            effective_date=entry.effective_date,
        )

    return RegulatoryReference(
        source_key=entry.source_key,
        verification_status="verified",
        summary=f"{entry.circular_ref}: {entry.summary}",
        effective_date=entry.effective_date,
    )
