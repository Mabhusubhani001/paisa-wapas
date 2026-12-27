"""Isolated Sarvam Saaras STT adapter (`saaras:v4`)."""

import asyncio
from pathlib import Path
import time
from typing import Literal

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.core.api_error import ApiError

from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import STTTranscriptResult

SAARAS_MODEL_NAME = "saaras:v4"
_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503})
_FINANCE_KEYTERMS = [
    "UPI",
    "EMI",
    "SIP",
    "rupees",
    "rupaye",
    "lakh",
    "crore",
    "paisa",
    "GPay",
    "PhonePe",
    "Paytm",
]

_SUPPORTED_STT_LANGUAGES = frozenset(
    {
        "unknown",
        "hi-IN",
        "bn-IN",
        "kn-IN",
        "ml-IN",
        "mr-IN",
        "od-IN",
        "pa-IN",
        "ta-IN",
        "te-IN",
        "en-IN",
        "gu-IN",
        "as-IN",
        "ur-IN",
        "ne-IN",
        "kok-IN",
        "ks-IN",
        "sd-IN",
        "sa-IN",
        "sat-IN",
        "mni-IN",
        "brx-IN",
        "mai-IN",
        "doi-IN",
    }
)

_MIME_TO_CODEC = {
    "audio/webm": "webm",
    "video/webm": "webm",
    "audio/ogg": "ogg",
    "audio/opus": "opus",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "mp4",
    "audio/x-m4a": "x-m4a",
    "audio/m4a": "x-m4a",
    "audio/aac": "aac",
    "audio/flac": "flac",
    "audio/x-flac": "flac",
}

_EXT_TO_CODEC = {
    ".webm": "webm",
    ".ogg": "ogg",
    ".opus": "opus",
    ".wav": "wav",
    ".mp3": "mp3",
    ".mp4": "mp4",
    ".m4a": "x-m4a",
    ".aac": "aac",
    ".flac": "flac",
}


def resolve_audio_codec(mime_type: str | None, filename: str | None) -> str | None:
    """Resolve SDK `input_audio_codec` literal from MIME type (with parameters stripped) or filename."""
    if mime_type:
        base_mime = mime_type.split(";", 1)[0].strip().lower()
        if base_mime in _MIME_TO_CODEC:
            return _MIME_TO_CODEC[base_mime]
    if filename:
        ext = Path(filename).suffix.lower()
        if ext in _EXT_TO_CODEC:
            return _EXT_TO_CODEC[ext]
    return None


def _normalize_stt_language(language_hint: str) -> str:
    cleaned = language_hint.strip()
    if cleaned in ("", "auto", "enhi", "hinglish"):
        return "unknown"
    return cleaned if cleaned in _SUPPORTED_STT_LANGUAGES else "unknown"


class SarvamSTTAdapter:
    """Async adapter wrapping Sarvam Saaras REST STT (`saaras:v4`)."""

    def __init__(
        self,
        api_key: str,
        *,
        pricing_table_version: str = "2026-12-v1",
        connect_timeout: float = 10.0,
        read_timeout: float = 30.0,
    ) -> None:
        self._api_key = api_key
        self._pricing_table_version = pricing_table_version
        self._timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=15.0,
            pool=10.0,
        )

    def _usage_record(
        self,
        *,
        latency_ms: int,
        status: Literal["ok", "timeout", "error", "fallback"],
        input_bytes: int | None = None,
        output_chars: int | None = None,
        error_code: str | None = None,
    ) -> AdapterUsageRecord:
        return AdapterUsageRecord(
            sarvam_product="saaras",
            model_name=SAARAS_MODEL_NAME,
            latency_ms=latency_ms,
            usage_source="local_estimate",
            provider_usage=None,
            input_units=input_bytes,
            output_units=output_chars,
            estimated_cost_paise=None,
            pricing_table_version=self._pricing_table_version,
            status=status,
            error_code=error_code,
        )

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "clip.webm",
        mime_type: str = "audio/webm",
        language_code: str = "unknown",
    ) -> tuple[STTTranscriptResult | None, AdapterUsageRecord]:
        started = time.monotonic()
        if not audio_bytes:
            return None, self._usage_record(
                latency_ms=0,
                status="error",
                input_bytes=0,
                error_code="empty_audio",
            )
        if not self._api_key or self._api_key == "your_sarvam_api_key_here":
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                input_bytes=len(audio_bytes),
                error_code="missing_api_key",
            )

        codec = resolve_audio_codec(mime_type, filename)
        norm_lang = _normalize_stt_language(language_code)
        base_mime = mime_type.split(";", 1)[0].strip() or "audio/webm"

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as http_client:
                client = AsyncSarvamAI(
                    api_subscription_key=self._api_key,
                    httpx_client=http_client,
                )

                response = None
                for attempt in range(2):
                    try:
                        kwargs: dict[str, object] = {
                            "file": (filename, audio_bytes, base_mime),
                            "model": SAARAS_MODEL_NAME,
                            "mode": "codemix",
                            "language_code": norm_lang,
                            "keyterms": _FINANCE_KEYTERMS,
                        }
                        if codec is not None:
                            kwargs["input_audio_codec"] = codec
                        response = await client.speech_to_text.transcribe(**kwargs)  # type: ignore[arg-type]
                        break
                    except ApiError as api_err:
                        if api_err.status_code in _RETRYABLE_STATUS_CODES and attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        raise

                latency_ms = int((time.monotonic() - started) * 1000)
                transcript = str(getattr(response, "transcript", "") or "").strip()
                if not transcript:
                    return None, self._usage_record(
                        latency_ms=latency_ms,
                        status="error",
                        input_bytes=len(audio_bytes),
                        error_code="empty_transcript",
                    )

                detected = str(getattr(response, "language_code", None) or norm_lang)
                if detected == "unknown":
                    detected = "en-IN"
                prob = getattr(response, "language_probability", None)
                return (
                    STTTranscriptResult(
                        transcript=transcript,
                        language_code=detected,
                        language_probability=float(prob) if prob is not None else None,
                    ),
                    self._usage_record(
                        latency_ms=latency_ms,
                        status="ok",
                        input_bytes=len(audio_bytes),
                        output_chars=len(transcript),
                    ),
                )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="timeout",
                input_bytes=len(audio_bytes),
                error_code="timeout",
            )
        except ApiError as api_err:
            code = f"http_{api_err.status_code}" if api_err.status_code else "api_error"
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                input_bytes=len(audio_bytes),
                error_code=code,
            )
        except Exception:
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                input_bytes=len(audio_bytes),
                error_code="unexpected_adapter_error",
            )
