"""Unit tests for integer-paise currency helpers and illustrative SIP calculator."""

from decimal import Decimal
import pytest

from backend.engine.money import paise_to_rupees_str, rupees_to_paise, sum_paise
from backend.engine.sip_calculator import (
    COMPOUNDING_CONVENTION,
    SIP_RULE_VERSION,
    calculate_illustrative_sip,
)


def test_rupees_to_paise_precision_and_float_rejection():
    assert rupees_to_paise("149.50") == 14950
    assert rupees_to_paise("₹1,25,000.00") == 12500000
    assert rupees_to_paise("Rs. 199.995") == 20000  # ROUND_HALF_UP
    assert rupees_to_paise(Decimal("499.00")) == 49900
    assert rupees_to_paise(500) == 50000
    assert rupees_to_paise("0") == 0

    with pytest.raises(TypeError):
        rupees_to_paise(149.50)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        rupees_to_paise(True)  # type: ignore[arg-type]


def test_paise_to_rupees_indian_formatting_and_sum():
    assert paise_to_rupees_str(0) == "₹0.00"
    assert paise_to_rupees_str(14950) == "₹149.50"
    assert paise_to_rupees_str(10000000) == "₹1,00,000.00"
    assert paise_to_rupees_str(123456789) == "₹12,34,567.89"
    assert paise_to_rupees_str(-49900) == "-₹499.00"
    assert sum_paise([49900, 19900, 100]) == 69900


def test_sip_calculator_edge_cases_and_illustrative_note():
    zero_amt = calculate_illustrative_sip(0)
    assert zero_amt.projected_value_paise == 0
    assert zero_amt.total_invested_paise == 0

    zero_rate = calculate_illustrative_sip(100_00, annual_rate_bps=0, years=5)
    assert zero_rate.total_invested_paise == 6000_00
    assert zero_rate.projected_value_paise == 6000_00

    # ₹500/month (50,000 paise) at 12% p.a. (1% monthly) for 10 years (120 months):
    # FV = 500 * ((1.01^120 - 1) / 0.01) = 1,15,019.344... -> 11501934 paise
    sip = calculate_illustrative_sip(500_00, annual_rate_bps=1200, years=10)
    assert sip.rule_version == SIP_RULE_VERSION
    assert sip.compounding_convention == COMPOUNDING_CONVENTION
    assert sip.total_invested_paise == 60_000_00
    assert sip.projected_value_paise == 11_501_934
    assert "illustrative assumption" in sip.assumption_note.lower()
    assert "not a guaranteed return" in sip.assumption_note.lower()
