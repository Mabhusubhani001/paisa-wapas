"""Deterministic Pre-Spend Pause math engine (Zero LLM Math)."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import re

from backend.engine.money import paise_to_rupees_str
from backend.engine.sip_calculator import (
    COMPOUNDING_CONVENTION,
    DEFAULT_ANNUAL_RATE_BPS,
    DEFAULT_YEARS,
    calculate_illustrative_sip,
)
from backend.schemas.voice import PreSpendBudgetImpact

PRE_SPEND_RULE_VERSION = "pre_spend_v1.0"

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Match explicit monetary expressions (prefixes like ₹/Rs/INR or suffixes like k/hazar/lakh/crore/rupees).
_EXPLICIT_PREFIX_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(crore|cr|lakh|lakhs|lac|hazar|हज़ार|हजार|k)?\b",
    re.IGNORECASE,
)
_UNIT_SUFFIX_RE = re.compile(
    r"\b(\d[\d,]*(?:\.\d{1,2})?)\s*(crore|cr|lakh|lakhs|lac|hazar|हज़ार|हजार|k|rupees|rupaye|रुपये|रुपए|inr|rs\.?)\b",
    re.IGNORECASE,
)
# Fallback plain number (>= 2 digits), avoiding obvious dates/durations/percentages.
_PLAIN_AMOUNT_RE = re.compile(
    r"\b(\d[\d,]*(?:\.\d{1,2})?)\b(?!\s*(?:%|percent|month|months|mo|yr|yrs|year|years|day|days|week|weeks|gb|mb|kg|g|ml|mg))",
    re.IGNORECASE,
)
_EMI_KEYWORDS_RE = re.compile(
    r"(?:\bemi\b|/month|\bper\s+month\b|\bmonthly\b|\bhar\s+mahine\b|\bmahine\b|\bsubscription\b|\bkist\b)",
    re.IGNORECASE,
)

_UNIT_MULTIPLIERS: dict[str, int] = {
    "k": 1_000,
    "hazar": 1_000,
    "हजार": 1_000,
    "हज़ार": 1_000,
    "lac": 100_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "cr": 10_000_000,
    "crore": 10_000_000,
    "rupees": 1,
    "rupaye": 1,
    "रुपये": 1,
    "रुपए": 1,
    "inr": 1,
    "rs": 1,
    "rs.": 1,
}


def _to_paise_with_unit(number_str: str, unit: str | None) -> int | None:
    cleaned = number_str.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None
    if dec <= 0:
        return None
    multiplier = _UNIT_MULTIPLIERS.get((unit or "").lower().strip(), 1)
    paise = (dec * Decimal(multiplier) * Decimal(100)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    value = int(paise)
    return value if value > 0 else None


def parse_proposed_spend_paise(text: str) -> tuple[int | None, bool]:
    """Deterministically parse a proposed INR spend amount and EMI flag from text/transcript."""
    normalized = text.translate(_DEVANAGARI_DIGITS).strip()
    if not normalized:
        return None, False

    is_emi = bool(_EMI_KEYWORDS_RE.search(normalized))

    for pattern in (_EXPLICIT_PREFIX_RE, _UNIT_SUFFIX_RE):
        for match in pattern.finditer(normalized):
            num_str = match.group(1)
            unit = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            paise = _to_paise_with_unit(num_str, unit)
            if paise is not None:
                return paise, is_emi

    for match in _PLAIN_AMOUNT_RE.finditer(normalized):
        num_str = match.group(1)
        plain_digits = num_str.replace(",", "").split(".")[0]
        # Skip single-digit counts (e.g. "1 sneaker") or unlikely year tokens if small context?
        if len(plain_digits) < 2:
            continue
        paise = _to_paise_with_unit(num_str, None)
        if paise is not None:
            return paise, is_emi

    return None, is_emi


def calculate_illustrative_lumpsum_fv(
    principal_paise: int,
    *,
    annual_rate_bps: int = DEFAULT_ANNUAL_RATE_BPS,
    years: int = DEFAULT_YEARS,
) -> int:
    """Compute illustrative future value of a one-time amount compounded monthly in Decimal."""
    if isinstance(principal_paise, (float, bool)) or not isinstance(principal_paise, int):
        raise TypeError("principal_paise must be an int.")
    if principal_paise < 0:
        raise ValueError("principal_paise cannot be negative.")
    if annual_rate_bps < 0 or years < 0:
        raise ValueError("annual_rate_bps and years cannot be negative.")
    if principal_paise == 0 or annual_rate_bps == 0 or years == 0:
        return principal_paise

    months = years * 12
    with localcontext() as ctx:
        ctx.prec = 34
        p = Decimal(principal_paise)
        monthly_rate = (Decimal(annual_rate_bps) / Decimal(10000)) / Decimal(12)
        fv = p * ((Decimal(1) + monthly_rate) ** months)
        return int(fv.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def evaluate_pre_spend_impact(
    transcript_or_text: str,
    *,
    monthly_budget_remaining_paise: int,
    proposed_spend_paise_override: int | None = None,
    is_recurring_emi_override: bool | None = None,
) -> PreSpendBudgetImpact:
    """Compute exact remaining budget runway and illustrative 10-year opportunity cost."""
    if isinstance(monthly_budget_remaining_paise, (float, bool)) or not isinstance(
        monthly_budget_remaining_paise, int
    ):
        raise TypeError("monthly_budget_remaining_paise must be an int.")
    if monthly_budget_remaining_paise < 0:
        raise ValueError("monthly_budget_remaining_paise cannot be negative.")

    parsed_paise, parsed_emi = parse_proposed_spend_paise(transcript_or_text)
    is_emi = parsed_emi if is_recurring_emi_override is None else is_recurring_emi_override

    if proposed_spend_paise_override is not None:
        if isinstance(proposed_spend_paise_override, (float, bool)) or not isinstance(
            proposed_spend_paise_override, int
        ):
            raise TypeError("proposed_spend_paise_override must be an int.")
        if proposed_spend_paise_override <= 0:
            raise ValueError("proposed_spend_paise_override must be positive.")
        spend_paise: int | None = proposed_spend_paise_override
        spend_source = "explicit_override"
    elif parsed_paise is not None:
        spend_paise = parsed_paise
        spend_source = "transcript_parsed"
    else:
        spend_paise = None
        spend_source = "not_detected"

    if spend_paise is None:
        budget_str = paise_to_rupees_str(monthly_budget_remaining_paise)
        return PreSpendBudgetImpact(
            rule_version=PRE_SPEND_RULE_VERSION,
            monthly_budget_remaining_paise=monthly_budget_remaining_paise,
            proposed_spend_paise=None,
            spend_source=spend_source,
            remaining_after_spend_paise=None,
            pct_budget_consumed_bps=None,
            pct_budget_consumed_display=None,
            is_recurring_emi=is_emi,
            illustrative_10yr_opportunity_cost_paise=None,
            opportunity_cost_assumption_note=None,
            deterministic_summary=(
                f"Declared remaining monthly budget is {budget_str}, but no specific spend amount "
                "was detected in your message. Add the rupee amount to compute exact runway impact."
            ),
        )

    remaining_after = monthly_budget_remaining_paise - spend_paise

    if monthly_budget_remaining_paise > 0:
        pct_bps_dec = (
            Decimal(spend_paise) * Decimal(10000) / Decimal(monthly_budget_remaining_paise)
        ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        pct_dec = (
            Decimal(spend_paise) * Decimal(100) / Decimal(monthly_budget_remaining_paise)
        ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        pct_bps = int(pct_bps_dec)
        pct_display = f"{pct_dec}%"
    else:
        pct_bps = None
        pct_display = "N/A (₹0.00 remaining budget)"

    rate_pct = Decimal(DEFAULT_ANNUAL_RATE_BPS) / Decimal(100)
    if is_emi:
        sip_res = calculate_illustrative_sip(
            spend_paise,
            annual_rate_bps=DEFAULT_ANNUAL_RATE_BPS,
            years=DEFAULT_YEARS,
        )
        opportunity_cost = sip_res.projected_value_paise
        assumption_note = sip_res.assumption_note
        cadence_label = "monthly commitment"
    else:
        opportunity_cost = calculate_illustrative_lumpsum_fv(
            spend_paise,
            annual_rate_bps=DEFAULT_ANNUAL_RATE_BPS,
            years=DEFAULT_YEARS,
        )
        assumption_note = (
            f"Illustrative lump-sum assumption at {rate_pct:.2f}% p.a. CAGR over {DEFAULT_YEARS} years "
            f"({COMPOUNDING_CONVENTION}); not a guaranteed return."
        )
        cadence_label = "one-time spend"

    spend_str = paise_to_rupees_str(spend_paise)
    after_str = paise_to_rupees_str(remaining_after)
    opp_str = paise_to_rupees_str(opportunity_cost)
    if remaining_after < 0:
        runway_phrase = (
            f"exceeds your remaining monthly budget by {paise_to_rupees_str(abs(remaining_after))} "
            f"(leaving {after_str})"
        )
    else:
        runway_phrase = f"consumes {pct_display} of remaining budget, leaving {after_str}"

    summary = (
        f"A {cadence_label} of {spend_str} {runway_phrase}. "
        f"Illustrative 10-year opportunity cost at {rate_pct:.2f}% p.a.*: {opp_str}."
    )

    return PreSpendBudgetImpact(
        rule_version=PRE_SPEND_RULE_VERSION,
        monthly_budget_remaining_paise=monthly_budget_remaining_paise,
        proposed_spend_paise=spend_paise,
        spend_source=spend_source,
        remaining_after_spend_paise=remaining_after,
        pct_budget_consumed_bps=pct_bps,
        pct_budget_consumed_display=pct_display,
        is_recurring_emi=is_emi,
        illustrative_10yr_opportunity_cost_paise=opportunity_cost,
        opportunity_cost_assumption_note=assumption_note,
        deterministic_summary=summary,
    )
