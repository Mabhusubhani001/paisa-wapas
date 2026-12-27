"""Isolated Sarvam Bulbul TTS adapter (`bulbul:v4-flash`)."""

import asyncio
import time
from typing import Literal

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.core.api_error import ApiError

from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import TTSAudioResult

BULBUL_MODEL_NAME = "bulbul:v4-flash"
MAX_TTS_CHARS = 2490
_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503})

# Verified against installed sarvamai==0.1.52 `text_to_speech.convert` speaker literals.
_LANGUAGE_SPEAKER_MAP: dict[str, tuple[str, str]] = {
    "en-IN": ("en-IN", "simran_en_customer"),
    "hi-IN": ("hi-IN", "aparna_hi_customer"),
    "enhi": ("hi-IN", "simran_enhi_customer"),
    "hinglish": ("hi-IN", "simran_enhi_customer"),
    "bn-IN": ("bn-IN", "roopa_bn_conversational"),
    "gu-IN": ("gu-IN", "bhavik_gu_conversation"),
    "kn-IN": ("kn-IN", "chaitra_kn_conversation"),
    "mr-IN": ("mr-IN", "ishita_mr_conversational"),
    "pa-IN": ("pa-IN", "anand_pa_conversation"),
    "ta-IN": ("ta-IN", "gokul_ta_narration"),
    "te-IN": ("te-IN", "kavitha_te_conversation"),
    # ml-IN and od-IN have no dedicated v4 prefix; any bulbul:v4-flash persona handles them.
    "ml-IN": ("ml-IN", "simran_en_customer"),
    "od-IN": ("od-IN", "simran_en_customer"),
}


def resolve_tts_voice(language_code: str) -> tuple[str, str]:
    """Return `(api_language_code, bulbul_v4_flash_speaker)` for a language preference."""
    key = language_code.strip()
    if key in _LANGUAGE_SPEAKER_MAP:
        return _LANGUAGE_SPEAKER_MAP[key]
    lowered = key.lower()
    for map_key, pair in _LANGUAGE_SPEAKER_MAP.items():
        if map_key.lower() == lowered:
            return pair
    return ("hi-IN", "simran_enhi_customer")


class SarvamTTSAdapter:
    """Async adapter wrapping Sarvam Bulbul REST TTS (`bulbul:v4-flash`)."""

    def __init__(
        self,
        api_key: str,
        *,
        pricing_table_version: str = "2026-12-v1",
        connect_timeout: float = 10.0,
        read_timeout: float = 25.0,
    ) -> None:
        self._api_key = api_key
        self._pricing_table_version = pricing_table_version
        self._timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=10.0,
            pool=10.0,
        )

    def _usage_record(
        self,
        *,
        latency_ms: int,
        status: Literal["ok", "timeout", "error", "fallback"],
        input_chars: int | None = None,
        output_chars: int | None = None,
        error_code: str | None = None,
    ) -> AdapterUsageRecord:
        return AdapterUsageRecord(
            sarvam_product="bulbul",
            model_name=BULBUL_MODEL_NAME,
            latency_ms=latency_ms,
            usage_source="local_estimate",
            provider_usage=None,
            input_units=input_chars,
            output_units=output_chars,
            estimated_cost_paise=None,
            pricing_table_version=self._pricing_table_version,
            status=status,
            error_code=error_code,
        )

    async def synthesize_speech(
        self,
        text: str,
        *,
        language_code: str = "enhi",
    ) -> tuple[TTSAudioResult | None, AdapterUsageRecord]:
        started = time.monotonic()
        clean_text = text.strip()[:MAX_TTS_CHARS]
        if not clean_text:
            return None, self._usage_record(
                latency_ms=0,
                status="error",
                input_chars=0,
                error_code="empty_tts_text",
            )
        if not self._api_key or self._api_key == "your_sarvam_api_key_here":
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                input_chars=len(clean_text),
                error_code="missing_api_key",
            )

        api_lang, speaker = resolve_tts_voice(language_code)

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as http_client:
                client = AsyncSarvamAI(
                    api_subscription_key=self._api_key,
                    httpx_client=http_client,
                )

                response = None
                for attempt in range(2):
                    try:
                        response = await client.text_to_speech.convert(
                            text=clean_text,
                            language_code=api_lang,  # type: ignore[arg-type]
                            model=BULBUL_MODEL_NAME,
                            speaker=speaker,  # type: ignore[arg-type]
                            pitch=0.0,
                            pace=1.0,
                            loudness=1.0,
                            speech_sample_rate=22050,
                            enable_preprocessing=True,
                            output_audio_codec="mp3",
                        )
                        break
                    except ApiError as api_err:
                        if api_err.status_code in _RETRYABLE_STATUS_CODES and attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        raise

                latency_ms = int((time.monotonic() - started) * 1000)
                audios = getattr(response, "audios", None) or []
                if not audios or not isinstance(audios[0], str) or not audios[0].strip():
                    return None, self._usage_record(
                        latency_ms=latency_ms,
                        status="error",
                        input_chars=len(clean_text),
                        error_code="empty_tts_audio",
                    )

                audio_b64 = audios[0].strip()
                return (
                    TTSAudioResult(
                        audio_base64=audio_b64,
                        mime_type="audio/mpeg",
                        speaker=speaker,
                        language_code=api_lang,
                    ),
                    self._usage_record(
                        latency_ms=latency_ms,
                        status="ok",
                        input_chars=len(clean_text),
                        output_chars=len(audio_b64),
                    ),
                )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="timeout",
                input_chars=len(clean_text),
                error_code="timeout",
            )
        except ApiError as api_err:
            code = f"http_{api_err.status_code}" if api_err.status_code else "api_error"
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                input_chars=len(clean_text),
                error_code=code,
            )
        except Exception:
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                input_chars=len(clean_text),
                error_code="unexpected_adapter_error",
            )
