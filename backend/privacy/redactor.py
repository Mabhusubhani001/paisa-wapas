"""Upload validation, irreversible derivative redaction, and temp cleanup."""

from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import shutil
import tempfile
from typing import Iterator

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
import pymupdf

from backend.schemas.common import RedactionCheckStatus

ALLOWED_DOCUMENT_MIMES = frozenset(
    {"application/pdf", "image/png", "image/jpeg", "image/webp"}
)

# Regex rules tuned to mask personal identifiers without breaking UPI merchant strings.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pan", re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")),
    ("aadhaar_like", re.compile(r"\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b")),
    ("mobile_in", re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{9}(?!\d)")),
    ("bank_account", re.compile(r"(?<!\d)\d{11,18}(?!\d)")),
    (
        "labeled_account",
        re.compile(
            r"(?i)(?:a/c|acct|account)[ \t]*(?:no\.?|number|#)?[ \t]*[:\-][ \t]*([A-Z0-9*X\-]{6,20})"
        ),
    ),
    ("ifsc", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    (
        "labeled_name",
        re.compile(
            r"(?i)\b(?:customer[ \t]+name|account[ \t]+holder|name)[ \t]*[:\-][ \t]*([A-Za-z][A-Za-z .]{2,40})"
        ),
    ),
)

_STORAGE_LABELS = {
    "pan": "[REDACTED_PAN]",
    "aadhaar_like": "[REDACTED_AADHAAR]",
    "mobile_in": "[REDACTED_PHONE]",
    "bank_account": "[REDACTED_ACCOUNT]",
    "labeled_account": "[REDACTED_ACCOUNT]",
    "ifsc": "[REDACTED_IFSC]",
    "email": "[REDACTED_EMAIL]",
    "labeled_name": "[REDACTED_NAME]",
}


@dataclass(frozen=True)
class RedactedDocumentResult:
    """Result of upload validation and derivative redaction."""

    derivative_bytes: bytes
    mime_type: str
    page_count: int
    redaction_check_status: RedactionCheckStatus
    detected_categories_before: list[str]
    residual_categories_after: list[str]
    redaction_note: str


@contextmanager
def isolated_temp_dir(prefix: str = "paisawapas_") -> Iterator[Path]:
    """Create a temporary directory and guarantee deletion in finally."""
    tmp_dir = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield tmp_dir
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def detect_document_mime(raw_bytes: bytes) -> str:
    """Inspect magic bytes to determine document MIME type."""
    if raw_bytes.startswith(b"%PDF-"):
        return "application/pdf"
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(
        status_code=400,
        detail={
            "error_code": "unsupported_file_type",
            "message": "Only PDF, PNG, JPEG, and WEBP files are supported.",
        },
    )


def validate_upload_bytes(
    raw_bytes: bytes,
    *,
    max_upload_bytes: int,
    max_pdf_pages: int,
    declared_mime: str | None = None,
) -> tuple[str, int]:
    """Validate upload size, magic bytes, container integrity, and page cap."""
    if not raw_bytes:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "empty_file",
                "message": "Uploaded file is empty.",
            },
        )
    if len(raw_bytes) > max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail={
                "error_code": "file_too_large",
                "message": f"File exceeds maximum size of {max_upload_bytes} bytes.",
            },
        )

    detected_mime = detect_document_mime(raw_bytes)
    if declared_mime:
        normalized_declared = declared_mime.strip().lower()
        if normalized_declared in ("image/jpg", "image/pjpeg"):
            normalized_declared = "image/jpeg"
        if (
            normalized_declared
            and normalized_declared != "application/octet-stream"
            and normalized_declared != detected_mime
        ):
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "mime_mismatch",
                    "message": "Declared file MIME type does not match file contents.",
                },
            )

    if detected_mime == "application/pdf":
        try:
            with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "error_code": "encrypted_pdf",
                            "message": "Password-protected PDFs are not supported.",
                        },
                    )
                page_count = doc.page_count
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "invalid_pdf",
                    "message": "Uploaded PDF could not be parsed.",
                },
            ) from exc

        if page_count < 1 or page_count > max_pdf_pages:
            raise HTTPException(
                status_code=400,
                detail={
                    "error_code": "page_limit_exceeded",
                    "message": f"PDF must contain between 1 and {max_pdf_pages} pages.",
                },
            )
        return detected_mime, page_count

    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "invalid_image",
                "message": "Uploaded image is invalid or corrupted.",
            },
        ) from exc

    return detected_mime, 1


def detect_pii_patterns(text: str) -> dict[str, list[str]]:
    """Return non-empty PII pattern matches keyed by pattern category."""
    findings: dict[str, list[str]] = {}
    for category, pattern in _PII_PATTERNS:
        matches: list[str] = []
        for match in pattern.finditer(text):
            value = match.group(1) if match.lastindex else match.group(0)
            cleaned = value.strip()
            if cleaned and cleaned not in matches:
                matches.append(cleaned)
        if matches:
            findings[category] = matches
    return findings


def sanitize_text_for_storage(text: str) -> str:
    """Replace recognized PII patterns with category placeholders before persistence/logging."""
    sanitized = text
    for category, pattern in _PII_PATTERNS:
        label = _STORAGE_LABELS[category]
        if category in ("labeled_account", "labeled_name"):
            sanitized = pattern.sub(
                lambda m, lbl=label: m.group(0).replace(m.group(1), lbl),
                sanitized,
            )
        else:
            sanitized = pattern.sub(label, sanitized)
    return sanitized


def _strip_image_metadata(raw_bytes: bytes, mime_type: str) -> bytes:
    """Apply EXIF orientation, then copy pixels into a fresh buffer without EXIF metadata."""
    with Image.open(BytesIO(raw_bytes)) as img:
        oriented = ImageOps.exif_transpose(img)
        mode = (
            "RGB"
            if mime_type == "image/jpeg" and oriented.mode not in ("RGB", "L")
            else oriented.mode
        )
        converted = oriented.convert(mode) if converted_needed(oriented.mode, mode) else oriented
        clean = Image.new(converted.mode, converted.size)
        clean.paste(converted)
        out = BytesIO()
        fmt = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}[mime_type]
        clean.save(out, format=fmt)
        return out.getvalue()


def converted_needed(current_mode: str, target_mode: str) -> bool:
    """Return whether Pillow mode conversion is required before saving."""
    return current_mode != target_mode


def _redact_pdf_derivative(raw_bytes: bytes) -> tuple[bytes, list[str], list[str], str]:
    """Apply irreversible PyMuPDF redactions and inspect derivative text layer."""
    before_cats: set[str] = set()
    with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
        for page in doc:
            page_text = page.get_text("text")
            matches_by_cat = detect_pii_patterns(page_text)
            before_cats.update(matches_by_cat.keys())
            for values in matches_by_cat.values():
                for term in values:
                    for rect in page.search_for(term):
                        page.add_redact_annot(rect, fill=(0, 0, 0))
            if matches_by_cat:
                page.apply_redactions()

        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:
            pass

        out = BytesIO()
        doc.save(out, garbage=4, deflate=True)
        derivative_bytes = out.getvalue()

    after_cats: set[str] = set()
    extracted_chars = 0
    with pymupdf.open(stream=derivative_bytes, filetype="pdf") as check_doc:
        for page in check_doc:
            residual_text = page.get_text("text")
            extracted_chars += len(residual_text.strip())
            after_cats.update(detect_pii_patterns(residual_text).keys())

    if after_cats:
        note = "Residual PII patterns were detected in the PDF text layer after automated redaction."
    elif extracted_chars == 0:
        note = "PDF contains no selectable text layer (scanned/image PDF); pixel text is not locally OCR-verified."
    else:
        note = "Irreversible PDF redactions and metadata removal passed automated text-layer checks."

    return derivative_bytes, sorted(before_cats), sorted(after_cats), note


def redact_derivative_document(
    raw_bytes: bytes,
    *,
    max_upload_bytes: int,
    max_pdf_pages: int,
    redact_pii: bool = True,
    declared_mime: str | None = None,
) -> RedactedDocumentResult:
    """Validate upload and produce a derivative copy with optional PII redaction."""
    mime_type, page_count = validate_upload_bytes(
        raw_bytes,
        max_upload_bytes=max_upload_bytes,
        max_pdf_pages=max_pdf_pages,
        declared_mime=declared_mime,
    )

    if not redact_pii:
        return RedactedDocumentResult(
            derivative_bytes=raw_bytes,
            mime_type=mime_type,
            page_count=page_count,
            redaction_check_status="redaction_disabled",
            detected_categories_before=[],
            residual_categories_after=[],
            redaction_note="User disabled derivative PII redaction.",
        )

    if mime_type == "application/pdf":
        derivative_bytes, before_cats, after_cats, note = _redact_pdf_derivative(raw_bytes)
        status: RedactionCheckStatus = (
            "residual_pattern_detected" if after_cats else "passed_automated_check"
        )
        return RedactedDocumentResult(
            derivative_bytes=derivative_bytes,
            mime_type=mime_type,
            page_count=page_count,
            redaction_check_status=status,
            detected_categories_before=before_cats,
            residual_categories_after=after_cats,
            redaction_note=note,
        )

    clean_image_bytes = _strip_image_metadata(raw_bytes, mime_type)
    return RedactedDocumentResult(
        derivative_bytes=clean_image_bytes,
        mime_type=mime_type,
        page_count=1,
        redaction_check_status="passed_automated_check",
        detected_categories_before=[],
        residual_categories_after=[],
        redaction_note=(
            "Image EXIF/metadata stripped on derivative copy; raw image pixels are "
            "not locally OCR-scanned prior to Document AI extraction."
        ),
    )
