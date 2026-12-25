"""Deterministic illustrative SIP compounding calculator using Decimal."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

SIP_RULE_VERSION = "sip_v1.0"
DEFAULT_ANNUAL_RATE_BPS = 1200  # 12.00% p.a. illustrative benchmark
DEFAULT_YEARS = 10
COMPOUNDING_CONVENTION = "monthly_end_of_period"


@dataclass(frozen=True)
class SipProjectionResult:
    """Deterministic illustrative SIP projection in integer paise."""

    monthly_amount_paise: int
    annual_rate_bps: int
    years: int
    compounding_convention: str
    total_invested_paise: int
    projected_value_paise: int
    rule_version: str
    assumption_note: str


def calculate_illustrative_sip(
    monthly_amount_paise: int,
    *,
    annual_rate_bps: int = DEFAULT_ANNUAL_RATE_BPS,
    years: int = DEFAULT_YEARS,
) -> SipProjectionResult:
    """Compute illustrative future value of a monthly SIP using Decimal arithmetic."""
    if isinstance(monthly_amount_paise, (float, bool)) or not isinstance(monthly_amount_paise, int):
        raise TypeError("monthly_amount_paise must be an int.")
    if monthly_amount_paise < 0:
        raise ValueError("monthly_amount_paise cannot be negative.")
    if annual_rate_bps < 0:
        raise ValueError("annual_rate_bps cannot be negative.")
    if years < 0:
        raise ValueError("years cannot be negative.")

    months = years * 12
    total_invested = monthly_amount_paise * months
    rate_pct = Decimal(annual_rate_bps) / Decimal(100)
    assumption_note = (
        f"Illustrative assumption at {rate_pct:.2f}% p.a. CAGR over {years} years "
        f"({COMPOUNDING_CONVENTION}); not a guaranteed return."
    )

    if monthly_amount_paise == 0 or months == 0:
        return SipProjectionResult(
            monthly_amount_paise=monthly_amount_paise,
            annual_rate_bps=annual_rate_bps,
            years=years,
            compounding_convention=COMPOUNDING_CONVENTION,
            total_invested_paise=total_invested,
            projected_value_paise=total_invested,
            rule_version=SIP_RULE_VERSION,
            assumption_note=assumption_note,
        )

    if annual_rate_bps == 0:
        return SipProjectionResult(
            monthly_amount_paise=monthly_amount_paise,
            annual_rate_bps=annual_rate_bps,
            years=years,
            compounding_convention=COMPOUNDING_CONVENTION,
            total_invested_paise=total_invested,
            projected_value_paise=total_invested,
            rule_version=SIP_RULE_VERSION,
            assumption_note=assumption_note,
        )

    with localcontext() as ctx:
        ctx.prec = 34
        p = Decimal(monthly_amount_paise)
        monthly_rate = (Decimal(annual_rate_bps) / Decimal(10000)) / Decimal(12)
        growth_factor = (Decimal(1) + monthly_rate) ** months
        fv = p * ((growth_factor - Decimal(1)) / monthly_rate)
        projected_paise = int(fv.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    return SipProjectionResult(
        monthly_amount_paise=monthly_amount_paise,
        annual_rate_bps=annual_rate_bps,
        years=years,
        compounding_convention=COMPOUNDING_CONVENTION,
        total_invested_paise=total_invested,
        projected_value_paise=projected_paise,
        rule_version=SIP_RULE_VERSION,
        assumption_note=assumption_note,
    )
