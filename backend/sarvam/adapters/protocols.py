"""Python Protocols for swappable, independently testable Sarvam adapters."""

from typing import Literal, Protocol
from backend.schemas.audit import (
    AuditFinding,
    AuditSessionResponse,
    PrismTriageResult,
    RecoveryGuidance,
)
from backend.schemas.extraction import ExtractedDocument
from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import (
    PreSpendBudgetImpact,
    PreSpendPrismAssessment,
    STTTranscriptResult,
    TTSAudioResult,
)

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

    async def triage_pre_spend(
        self,
        *,
        transcript: str,
        impact: PreSpendBudgetImpact,
        language: str = "enhi",
    ) -> tuple[PreSpendPrismAssessment | None, AdapterUsageRecord]:
        """Assess spending impact risk for a proposed pre-spend pause check."""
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

    async def generate_pre_spend_reflection(
        self,
        *,
        transcript: str,
        impact: PreSpendBudgetImpact,
        assessment: PreSpendPrismAssessment | None,
        language: str = "enhi",
    ) -> tuple[str | None, AdapterUsageRecord]:
        """Generate a short vernacular pre-spend reflection grounded in deterministic numbers."""
        ...

    async def generate_audio_brief(
        self,
        *,
        session: AuditSessionResponse,
        language: str = "enhi",
    ) -> tuple[str | None, AdapterUsageRecord]:
        """Generate a short vernacular family audio brief summarizing deterministic audit totals."""
        ...


class STTProtocol(Protocol):
    """Contract for Sarvam Saaras Speech-to-Text adapters."""

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "clip.webm",
        mime_type: str = "audio/webm",
        language_code: str = "unknown",
    ) -> tuple[STTTranscriptResult | None, AdapterUsageRecord]:
        """Transcribe short audio clips without raising unhandled errors."""
        ...


class TTSProtocol(Protocol):
    """Contract for Sarvam Bulbul Text-to-Speech adapters."""

    async def synthesize_speech(
        self,
        text: str,
        *,
        language_code: str = "enhi",
    ) -> tuple[TTSAudioResult | None, AdapterUsageRecord]:
        """Synthesize plain-language speech audio without raising unhandled errors."""
        ...
