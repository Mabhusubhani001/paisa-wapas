"""Shared Pydantic v2 value types and status literals."""

from typing import Literal
from pydantic import BaseModel, Field

VerificationStatus = Literal["confirmed", "probable", "unverified", "rejected"]
ExtractionStatus = Literal["validated", "partial", "failed"]
RedactionCheckStatus = Literal[
    "passed_automated_check",
    "residual_pattern_detected",
    "redaction_disabled",
]


class MoneyPaise(BaseModel):
    """Exact monetary amount stored in integer paise to prevent float drift."""

    amount_paise: int
    currency: Literal["INR"] = "INR"


class Provenance(BaseModel):
    """Auditable source reference without unmasked PII."""

    page_no: int | None = Field(default=None, ge=1)
    row_index: int | None = Field(default=None, ge=0)
    raw_text_redacted: str = Field(..., min_length=1)
