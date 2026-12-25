"""Isolated Sarvam AI product adapters."""

from backend.sarvam.adapters.doc_ai_adapter import SarvamDocumentAIAdapter
from backend.sarvam.adapters.protocols import DocumentAIProtocol

__all__ = ["DocumentAIProtocol", "SarvamDocumentAIAdapter"]
