"""Unit tests for regulatory source registry and strict effective-date enforcement."""

from datetime import date

from backend.engine.regulatory import REGULATORY_REGISTRY, resolve_regulatory_reference


def test_effective_date_enforcement_blocks_prior_and_missing_dates():
    # Effective 2024-03-07
    before = resolve_regulatory_reference(
        "rbi_credit_card_past_due_3day",
        transaction_date=date(2024, 3, 6),
    )
    assert before.verification_status == "not_applicable"
    assert "does not apply retroactively" in (before.summary or "")

    missing_date = resolve_regulatory_reference(
        "rbi_credit_card_past_due_3day",
        transaction_date=None,
    )
    assert missing_date.verification_status == "unresolved"

    on_effective = resolve_regulatory_reference(
        "rbi_credit_card_past_due_3day",
        transaction_date=date(2024, 3, 7),
    )
    assert on_effective.verification_status == "verified"
    assert "not an extension of the interest-free credit period" in (on_effective.summary or "").lower()


def test_unresolved_rule_never_promoted_to_verified():
    for key in ("rbi_sms_alert_charges", "npci_upi_autopay", "nppa_dpco_2013", "rbi_emandate_2026_consolidated"):
        assert REGULATORY_REGISTRY[key].verification_status == "unresolved"
        ref = resolve_regulatory_reference(key, transaction_date=date(2026, 12, 1))
        assert ref.verification_status == "unresolved"
