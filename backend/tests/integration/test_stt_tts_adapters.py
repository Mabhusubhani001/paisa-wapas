"""Integration and resilience tests for Sarvam Saaras STT and Bulbul TTS adapters."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from backend.sarvam.adapters.stt_adapter import SarvamSTTAdapter, resolve_audio_codec
from backend.sarvam.adapters.tts_adapter import SarvamTTSAdapter, resolve_tts_voice


def test_codec_and_speaker_resolution_match_sdk_constraints() -> None:
    assert resolve_audio_codec("audio/webm;codecs=opus", "clip.webm") == "webm"
    assert resolve_audio_codec("audio/mp4", "voice.mp4") == "mp4"
    assert resolve_audio_codec("", "note.m4a") == "x-m4a"

    assert resolve_tts_voice("en-IN") == ("en-IN", "simran_en_customer")
    assert resolve_tts_voice("enhi") == ("hi-IN", "simran_enhi_customer")
    assert resolve_tts_voice("te-IN") == ("te-IN", "kavitha_te_conversation")
    assert resolve_tts_voice("ml-IN") == ("ml-IN", "simran_en_customer")


async def test_stt_adapter_success_and_failure_degrade_safely() -> None:
    adapter = SarvamSTTAdapter(api_key="test-key")
    mock_client = MagicMock()
    mock_client.speech_to_text.transcribe = AsyncMock(
        return_value=SimpleNamespace(
            transcript="Kya mujhe ₹5,000 ke headphones lene chahiye?",
            language_code="hi-IN",
            language_probability=0.94,
        )
    )

    with patch("backend.sarvam.adapters.stt_adapter.AsyncSarvamAI", return_value=mock_client):
        result, usage = await adapter.transcribe_audio(
            b"fake-webm-bytes",
            filename="pause.webm",
            mime_type="audio/webm;codecs=opus",
            language_code="enhi",
        )

    assert result is not None
    assert "₹5,000" in result.transcript
    assert result.language_code == "hi-IN"
    assert usage.sarvam_product == "saaras"
    assert usage.status == "ok"

    mock_client.speech_to_text.transcribe = AsyncMock(
        side_effect=httpx.ReadTimeout("timed out")
    )
    with patch("backend.sarvam.adapters.stt_adapter.AsyncSarvamAI", return_value=mock_client):
        timed_out_res, timed_out_usage = await adapter.transcribe_audio(
            b"fake-webm-bytes",
            filename="pause.webm",
            mime_type="audio/webm",
        )

    assert timed_out_res is None
    assert timed_out_usage.status == "timeout"
    assert timed_out_usage.error_code == "timeout"


async def test_tts_adapter_success_and_failure_degrade_safely() -> None:
    adapter = SarvamTTSAdapter(api_key="test-key")
    mock_client = MagicMock()
    mock_client.text_to_speech.convert = AsyncMock(
        return_value=SimpleNamespace(audios=["UklGRmockbase64audio=="])
    )

    with patch("backend.sarvam.adapters.tts_adapter.AsyncSarvamAI", return_value=mock_client):
        result, usage = await adapter.synthesize_speech(
            "आपका बचा हुआ budget ₹6,000 है।",
            language_code="hi-IN",
        )

    assert result is not None
    assert result.audio_base64 == "UklGRmockbase64audio=="
    assert result.speaker == "aparna_hi_customer"
    assert result.mime_type == "audio/mpeg"
    assert usage.sarvam_product == "bulbul"
    assert usage.status == "ok"

    mock_client.text_to_speech.convert = AsyncMock(
        side_effect=asyncio.TimeoutError()
    )
    with patch("backend.sarvam.adapters.tts_adapter.AsyncSarvamAI", return_value=mock_client):
        err_res, err_usage = await adapter.synthesize_speech(
            "Hello world",
            language_code="en-IN",
        )

    assert err_res is None
    assert err_usage.status == "timeout"
