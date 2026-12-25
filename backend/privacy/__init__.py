"""Privacy controls: explicit consent and irreversible derivative redaction."""

from backend.privacy.consent import (
    EXTERNAL_PROCESSING_DISCLOSURE,
    require_external_processing_consent,
)
from backend.privacy.redactor import (
    RedactedDocumentResult,
    detect_document_mime,
    detect_pii_patterns,
    isolated_temp_dir,
    redact_derivative_document,
    sanitize_text_for_storage,
    validate_upload_bytes,
)

__all__ = [
    "EXTERNAL_PROCESSING_DISCLOSURE",
    "RedactedDocumentResult",
    "detect_document_mime",
    "detect_pii_patterns",
    "isolated_temp_dir",
    "redact_derivative_document",
    "require_external_processing_consent",
    "sanitize_text_for_storage",
    "validate_upload_bytes",
]
