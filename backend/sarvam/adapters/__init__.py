"""Isolated Sarvam AI product adapters."""

from backend.sarvam.adapters.doc_ai_adapter import SarvamDocumentAIAdapter
from backend.sarvam.adapters.llm_adapter import SarvamLLMAdapter
from backend.sarvam.adapters.prism_adapter import SarvamPrismAdapter
from backend.sarvam.adapters.protocols import (
    DocumentAIProtocol,
    LLMGuidanceProtocol,
    PrismProtocol,
    STTProtocol,
    TTSProtocol,
)
from backend.sarvam.adapters.stt_adapter import SarvamSTTAdapter
from backend.sarvam.adapters.tts_adapter import SarvamTTSAdapter

__all__ = [
    "DocumentAIProtocol",
    "LLMGuidanceProtocol",
    "PrismProtocol",
    "STTProtocol",
    "TTSProtocol",
    "SarvamDocumentAIAdapter",
    "SarvamLLMAdapter",
    "SarvamPrismAdapter",
    "SarvamSTTAdapter",
    "SarvamTTSAdapter",
]
