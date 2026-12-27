"""Unit tests for deterministic Pre-Spend Pause math and rupee parsing."""

import pytest

from backend.engine.pre_spend import (
    PRE_SPEND_RULE_VERSION,
    calculate_illustrative_lumpsum_fv,
    evaluate_pre_spend_impact,
    parse_proposed_spend_paise,
)


def test_parse_proposed_spend_handles_rupees_k_lakh_emi_and_ignores_durations() -> None:
    assert parse_proposed_spend_paise("Should I buy ₹18,000 sneakers right now?") == (
        1_800_000,
        False,
    )
    assert parse_proposed_spend_paise("Thinking of spending 18.5k on a new phone") == (
        1_850_000,
        False,
    )
    assert parse_proposed_spend_paise("1.5 lakh bike booking") == (15_000_000, False)
    assert parse_proposed_spend_paise("3,500 per month EMI for 12 months") == (
        350_000,
        True,
    )
    assert parse_proposed_spend_paise("10 days trip without amount mentioned") == (
        None,
        False,
    )


def test_evaluate_pre_spend_impact_one_time_and_emi_exact_paise() -> None:
    impact = evaluate_pre_spend_impact(
        "Thinking of spending ₹6,000 on headphones",
        monthly_budget_remaining_paise=1_200_000,  # ₹12,000
    )
    assert impact.rule_version == PRE_SPEND_RULE_VERSION
    assert impact.spend_source == "transcript_parsed"
    assert impact.proposed_spend_paise == 600_000
    assert impact.remaining_after_spend_paise == 600_000
    assert impact.pct_budget_consumed_bps == 5000
    assert impact.pct_budget_consumed_display == "50.0%"
    expected_fv = calculate_illustrative_lumpsum_fv(600_000)
    assert impact.illustrative_10yr_opportunity_cost_paise == expected_fv
    assert expected_fv > 1_900_000
    assert "not a guaranteed return" in (impact.opportunity_cost_assumption_note or "")

    emi_impact = evaluate_pre_spend_impact(
        "Should I take ₹2,000 monthly EMI?",
        monthly_budget_remaining_paise=500_000,
        proposed_spend_paise_override=200_000,
        is_recurring_emi_override=True,
    )
    assert emi_impact.spend_source == "explicit_override"
    assert emi_impact.is_recurring_emi is True
    assert emi_impact.illustrative_10yr_opportunity_cost_paise is not None
    # Monthly ₹2,000 SIP over 10y is > ₹4.4L (44,000,000 paise)
    assert emi_impact.illustrative_10yr_opportunity_cost_paise > 44_000_000


def test_evaluate_pre_spend_rejects_float_budget() -> None:
    with pytest.raises(TypeError):
        evaluate_pre_spend_impact("₹500 coffee", monthly_budget_remaining_paise=500.0)  # type: ignore[arg-type]
