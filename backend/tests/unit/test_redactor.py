"""Unit tests for consent gate, magic-byte validation, derivative redaction, and temp cleanup."""

from io import BytesIO
from pathlib import Path
from fastapi import HTTPException
from PIL import Image
import pymupdf
import pytest

from backend.privacy import (
    detect_pii_patterns,
    isolated_temp_dir,
    redact_derivative_document,
    require_external_processing_consent,
    sanitize_text_for_storage,
    validate_upload_bytes,
)


def _make_pdf_bytes(lines: list[str], pages: int = 1, metadata: dict | None = None) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        y = 72
        for line in lines:
            page.insert_text((72, y), line, fontsize=11)
            y += 20
    if metadata:
        doc.set_metadata(metadata)
    out = BytesIO()
    doc.save(out)
    doc.close()
    return out.getvalue()


def _make_png_with_metadata() -> bytes:
    from PIL import PngImagePlugin

    img = Image.new("RGB", (64, 64), color=(20, 120, 80))
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Secret User Name")
    out = BytesIO()
    img.save(out, format="PNG", pnginfo=info)
    return out.getvalue()


def test_consent_gate_blocks_user_upload_and_allows_demo():
    with pytest.raises(HTTPException) as exc_info:
        require_external_processing_consent(False, is_synthetic_demo=False)
    assert exc_info.value.status_code == 400
    assert exc_info.value.detail["error_code"] == "consent_required"

    require_external_processing_consent(True, is_synthetic_demo=False)
    require_external_processing_consent(False, is_synthetic_demo=True)


def test_magic_byte_and_limit_validation():
    with pytest.raises(HTTPException) as bad_type:
        validate_upload_bytes(b"not a real pdf", max_upload_bytes=1024, max_pdf_pages=10)
    assert bad_type.value.detail["error_code"] == "unsupported_file_type"

    pdf_bytes = _make_pdf_bytes(["Hello"], pages=3)
    with pytest.raises(HTTPException) as too_many_pages:
        validate_upload_bytes(pdf_bytes, max_upload_bytes=1_000_000, max_pdf_pages=2)
    assert too_many_pages.value.detail["error_code"] == "page_limit_exceeded"

    with pytest.raises(HTTPException) as too_large:
        validate_upload_bytes(pdf_bytes, max_upload_bytes=100, max_pdf_pages=10)
    assert too_large.value.status_code == 413

    with pytest.raises(HTTPException) as mime_spoof:
        validate_upload_bytes(
            pdf_bytes,
            max_upload_bytes=1_000_000,
            max_pdf_pages=10,
            declared_mime="image/png",
        )
    assert mime_spoof.value.detail["error_code"] == "mime_mismatch"


def test_pdf_irreversible_redaction_removes_text_layer_and_metadata():
    raw_pdf = _make_pdf_bytes(
        [
            "Customer Name: Ramesh Kumar",
            "PAN: ABCDE1234F",
            "Mobile: +91 9876543210",
            "Account No: 123456789012",
            "Email: ramesh.kumar@example.com",
            "2026-11-05 UPI/NETFLIX/445512 Rs 499.00",
        ],
        metadata={"author": "Ramesh Kumar", "title": "Bank Statement"},
    )

    result = redact_derivative_document(
        raw_pdf,
        max_upload_bytes=10_000_000,
        max_pdf_pages=10,
        redact_pii=True,
    )

    assert result.mime_type == "application/pdf"
    assert result.redaction_check_status == "passed_automated_check"
    assert "pan" in result.detected_categories_before
    assert "mobile_in" in result.detected_categories_before
    assert "bank_account" in result.detected_categories_before
    assert "email" in result.detected_categories_before
    assert result.residual_categories_after == []

    with pymupdf.open(stream=result.derivative_bytes, filetype="pdf") as redacted_doc:
        assert not (redacted_doc.metadata or {}).get("author")
        text_after = "\n".join(p.get_text("text") for p in redacted_doc)
        assert "ABCDE1234F" not in text_after
        assert "9876543210" not in text_after
        assert "123456789012" not in text_after
        assert "ramesh.kumar@example.com" not in text_after
        # Non-PII transaction line needed for recurrence remains intact
        assert "UPI/NETFLIX/445512" in text_after


def test_redaction_disabled_status_and_image_metadata_strip():
    raw_pdf = _make_pdf_bytes(["PAN: ABCDE1234F"])
    disabled = redact_derivative_document(
        raw_pdf,
        max_upload_bytes=10_000_000,
        max_pdf_pages=10,
        redact_pii=False,
    )
    assert disabled.redaction_check_status == "redaction_disabled"

    png_bytes = _make_png_with_metadata()
    img_res = redact_derivative_document(
        png_bytes,
        max_upload_bytes=10_000_000,
        max_pdf_pages=10,
        redact_pii=True,
    )
    assert img_res.mime_type == "image/png"
    assert img_res.redaction_check_status == "passed_automated_check"
    with Image.open(BytesIO(img_res.derivative_bytes)) as clean_img:
        assert "Author" not in clean_img.info


def test_residual_pii_detector_and_storage_sanitizer():
    text = "PAN ABCDE1234F | Mobile 9876543210 | UPI/SPOTIFY/9981 | IFSC HDFC0001234"
    found = detect_pii_patterns(text)
    assert set(found.keys()) == {"pan", "mobile_in", "ifsc"}

    sanitized = sanitize_text_for_storage(text)
    assert "ABCDE1234F" not in sanitized
    assert "9876543210" not in sanitized
    assert "HDFC0001234" not in sanitized
    assert "UPI/SPOTIFY/9981" in sanitized


def test_isolated_temp_dir_cleans_up_on_exception():
    created_path: Path | None = None
    with pytest.raises(RuntimeError):
        with isolated_temp_dir() as tmp_dir:
            created_path = tmp_dir
            (tmp_dir / "secret.bin").write_bytes(b"temp")
            assert tmp_dir.exists()
            raise RuntimeError("boom")
    assert created_path is not None
    assert not created_path.exists()


def test_exif_orientation_transposed_before_stripping_metadata():
    # Portrait image stored rotated as 40x20 with EXIF Orientation=6 (Rotate 90 CW -> 20x40 upright)
    img = Image.new("RGB", (40, 20), color=(10, 80, 120))
    exif = img.getexif()
    exif[274] = 6  # Orientation tag
    out = BytesIO()
    img.save(out, format="JPEG", exif=exif.tobytes())

    res = redact_derivative_document(
        out.getvalue(),
        max_upload_bytes=10_000_000,
        max_pdf_pages=10,
        redact_pii=True,
    )
    assert res.mime_type == "image/jpeg"
    with Image.open(BytesIO(res.derivative_bytes)) as clean_img:
        assert clean_img.size == (20, 40)
        assert 274 not in clean_img.getexif()
