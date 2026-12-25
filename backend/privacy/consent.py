"""Explicit user consent enforcement and external processing disclosure."""

from fastapi import HTTPException

EXTERNAL_PROCESSING_DISCLOSURE = (
    "When you upload a statement, bill, or voice clip, PaisaWapas sends a "
    "redacted derivative copy (or audio clip) to Sarvam AI APIs for extraction "
    "and guidance. Raw files, audio blobs, and unmasked PII are never stored. "
    "Optional redaction reduces—but does not guarantee 100% elimination of—"
    "identifying text."
)


def require_external_processing_consent(
    consent_acknowledged: bool,
    *,
    is_synthetic_demo: bool = False,
) -> None:
    """Reject non-synthetic uploads unless explicit external-processing consent is given."""
    if is_synthetic_demo:
        return
    if not consent_acknowledged:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "consent_required",
                "message": (
                    "Explicit external-processing consent is required before "
                    "sending uploaded documents or audio to Sarvam AI."
                ),
            },
        )
