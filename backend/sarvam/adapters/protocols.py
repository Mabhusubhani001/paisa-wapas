"""Python Protocols for swappable, independently testable Sarvam adapters."""

from typing import Literal, Protocol
from backend.schemas.audit import AuditFinding, PrismTriageResult, RecoveryGuidance
from backend.schemas.extraction import ExtractedDocument
from backend.schemas.telemetry import AdapterUsageRecord

DocTypeLiteral = Literal["bank_statement", "credit_card_bill", "pharmacy_bill", "kirana_bill"]
UploadDocTypeLiteral = Literal[
    "auto", "bank_statement", "credit_card_bill", "pharmacy_bill", "kirana_bill"
]


class DocumentAIProtocol(Protocol):
    """Contract for Document AI extraction adapters."""

    async def extract_document(
        self,
        file_bytes: bytes,
        *,
        mime_type: str,
        doc_type: UploadDocTypeLiteral,
        page_count: int = 1,
        language: str = "en-IN",
    ) -> tuple[ExtractedDocument, AdapterUsageRecord]:
        """Extract structured rows or line items without raising unhandled errors."""
        ...


class PrismProtocol(Protocol):
    """Contract for Sarvam Prism decision/triage adapters."""

    async def triage_finding(
        self,
        finding: AuditFinding,
    ) -> tuple[PrismTriageResult | None, AdapterUsageRecord]:
        """Triage a deterministic finding into calibrated probabilities or degrade safely."""
        ...


class LLMGuidanceProtocol(Protocol):
    """Contract for Sarvam 105B grounded explanation and draft adapters."""

    async def generate_guidance(
        self,
        finding: AuditFinding,
        *,
        language: str = "en-IN",
    ) -> tuple[RecoveryGuidance | None, AdapterUsageRecord]:
        """Generate editable user-reviewable guidance grounded in deterministic facts."""
        ...
