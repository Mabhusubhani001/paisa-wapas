"""Deterministic Python financial audit engine (Zero LLM Math)."""

from backend.engine.autopay_detector import (
    RECURRENCE_RULE_VERSION,
    detect_recurring_debits,
    normalize_merchant,
)
from backend.engine.money import paise_to_rupees_str, rupees_to_paise, sum_paise
from backend.engine.sip_calculator import (
    COMPOUNDING_CONVENTION,
    DEFAULT_ANNUAL_RATE_BPS,
    DEFAULT_YEARS,
    SIP_RULE_VERSION,
    SipProjectionResult,
    calculate_illustrative_sip,
)

__all__ = [
    "COMPOUNDING_CONVENTION",
    "DEFAULT_ANNUAL_RATE_BPS",
    "DEFAULT_YEARS",
    "RECURRENCE_RULE_VERSION",
    "SIP_RULE_VERSION",
    "SipProjectionResult",
    "calculate_illustrative_sip",
    "detect_recurring_debits",
    "normalize_merchant",
    "paise_to_rupees_str",
    "rupees_to_paise",
    "sum_paise",
]
