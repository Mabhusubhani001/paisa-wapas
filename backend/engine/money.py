"""Exact integer-paise and Decimal currency helpers (Zero float arithmetic)."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Iterable

_CURRENCY_CLEAN_RE = re.compile(r"^(?:INR|RS\.?|₹)\s*", re.IGNORECASE)


def rupees_to_paise(value: str | int | Decimal) -> int:
    """Convert INR value (str, int, or Decimal) into exact integer paise."""
    if isinstance(value, (float, bool)):
        raise TypeError("Monetary inputs must be str, int, or Decimal — never float or bool.")

    if isinstance(value, int):
        return value * 100

    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        cleaned = _CURRENCY_CLEAN_RE.sub("", cleaned).strip()
        if not cleaned:
            raise ValueError("Empty monetary string.")
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid monetary string: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported monetary type: {type(value).__name__}")

    paise_dec = (dec * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(paise_dec)


def _format_indian_integer(num: int) -> str:
    """Format non-negative integer using Indian lakh/crore grouping."""
    s = str(num)
    if len(s) <= 3:
        return s
    last3 = s[-3:]
    rest = s[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last3


def paise_to_rupees_str(amount_paise: int) -> str:
    """Format integer paise as Indian Rupee display string (e.g., ₹1,49,500.00)."""
    if isinstance(amount_paise, (float, bool)) or not isinstance(amount_paise, int):
        raise TypeError("amount_paise must be an int.")
    sign = "-" if amount_paise < 0 else ""
    abs_paise = abs(amount_paise)
    rupees, paise = divmod(abs_paise, 100)
    return f"{sign}₹{_format_indian_integer(rupees)}.{paise:02d}"


def sum_paise(amounts: Iterable[int]) -> int:
    """Deterministically sum integer paise values."""
    total = 0
    for amt in amounts:
        if isinstance(amt, (float, bool)) or not isinstance(amt, int):
            raise TypeError("All summed amounts must be int paise.")
        total += amt
    return total
