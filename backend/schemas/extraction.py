"""Document extraction schemas separating transaction rows from invoice items."""

from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field

from backend.schemas.common import ExtractionStatus, Provenance


class PharmaAttributes(BaseModel):
    """Six-attribute structured medicine metadata for safe generic comparisons."""

    active_ingredient: str | None = None
    strength: str | None = None
    dosage_form: str | None = None
    formulation_type: str | None = None
    pack_size: int | None = Field(default=None, gt=0)


class BankTransactionRow(BaseModel):
    """Normalized bank or credit card transaction row."""

    txn_date: date | None = None
    description_redacted: str = Field(..., min_length=1)
    amount_paise: int = Field(..., ge=0)
    direction: Literal["debit", "credit"]
    balance_paise: int | None = None
    payment_channel: str | None = None
    provenance: Provenance


class InvoiceLineItem(BaseModel):
    """Normalized itemized pharmacy or kirana bill line item."""

    item_name: str = Field(..., min_length=1)
    quantity: Decimal | None = None
    mrp_paise: int | None = Field(default=None, ge=0)
    unit_price_paise: int | None = Field(default=None, ge=0)
    tax_paise: int | None = Field(default=None, ge=0)
    line_total_paise: int | None = Field(default=None, ge=0)
    pharma_attributes: PharmaAttributes | None = None
    provenance: Provenance


class ExtractedDocument(BaseModel):
    """Structured extraction output produced by Document AI adapter."""

    doc_type: Literal["bank_statement", "credit_card_bill", "pharmacy_bill", "kirana_bill"]
    language_detected: str = "en-IN"
    extraction_status: ExtractionStatus
    extraction_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    validation_errors: list[str] = Field(default_factory=list)
    declared_subtotal_paise: int | None = Field(default=None, ge=0)
    declared_discount_paise: int | None = Field(default=None, ge=0)
    declared_tax_paise: int | None = Field(default=None, ge=0)
    declared_grand_total_paise: int | None = Field(default=None, ge=0)
    transactions: list[BankTransactionRow] = Field(default_factory=list)
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
