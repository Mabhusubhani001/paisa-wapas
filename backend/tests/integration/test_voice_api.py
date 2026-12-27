"""Integration tests for Vernacular Pre-Spend Pause Assistant endpoint."""

from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import create_app
from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import (
    PreSpendBudgetImpact,
    PreSpendPrismAssessment,
    STTTranscriptResult,
    TTSAudioResult,
)


def _dummy_usage(product: str, *, status: str = "ok") -> AdapterUsageRecord:
    return AdapterUsageRecord(
        sarvam_product=product,  # type: ignore[arg-type]
        model_name=f"{product}-mock",
        latency_ms=42,
        usage_source="local_estimate",
        pricing_table_version="2026-12-v1",
        status=status,  # type: ignore[arg-type]
        error_code=None if status == "ok" else "simulated_failure",
    )


def test_pre_spend_consent_audio_size_and_empty_input_guards(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "voice_guard.db"))
    get_settings.cache_clear()
    app = create_app()

    with TestClient(app) as client:
        no_consent = client.post(
            "/api/voice/pre-spend-pause",
            data={
                "consent_acknowledged": "false",
                "monthly_budget_remaining_paise": "1000000",
                "text_input": "₹5,000 shoes",
            },
        )
        assert no_consent.status_code == 400
        assert no_consent.json()["error_code"] == "consent_required"

        empty_input = client.post(
            "/api/voice/pre-spend-pause",
            data={
                "consent_acknowledged": "true",
                "monthly_budget_remaining_paise": "1000000",
                "text_input": "   ",
            },
        )
        assert empty_input.status_code == 400
        assert empty_input.json()["error_code"] == "empty_pre_spend_input"

        oversized = client.post(
            "/api/voice/pre-spend-pause",
            data={
                "consent_acknowledged": "true",
                "monthly_budget_remaining_paise": "1000000",
            },
            files={"audio": ("big.webm", b"x" * (5_242_880 + 10), "audio/webm")},
        )
        assert oversized.status_code == 413
        assert oversized.json()["error_code"] == "audio_too_large"


def test_pre_spend_text_fallback_preserves_deterministic_math_and_never_claims_blocking(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "voice_text.db"))
    get_settings.cache_clear()
    app = create_app()

    class MockPrism:
        async def triage_finding(self, finding):
            return None, _dummy_usage("prism")

        async def triage_pre_spend(self, *, transcript, impact, language="enhi"):
            return (
                PreSpendPrismAssessment(
                    should_pause_prob=0.84,
                    risk_level="consider_waiting",
                    risk_confidence=0.89,
                    recommended_pause_window="sleep_24h",
                ),
                _dummy_usage("prism"),
            )

    class MockLLM:
        async def generate_guidance(self, finding, *, language="en-IN"):
            return None, _dummy_usage("105b")

        async def generate_pre_spend_reflection(
            self, *, transcript, impact: PreSpendBudgetImpact, assessment, language="enhi"
        ):
            return (
                "₹18,000 kharch karne ke baad aapka remaining budget ₹6,000.00 bachega. "
                "Kya aap is purchase par 24 ghante wait kar sakte hain?",
                _dummy_usage("105b"),
            )

    class MockTTS:
        async def synthesize_speech(self, text, *, language_code="enhi"):
            return (
                TTSAudioResult(
                    audio_base64="bW9jay1tcDM=",
                    mime_type="audio/mpeg",
                    speaker="simran_enhi_customer",
                    language_code="hi-IN",
                ),
                _dummy_usage("bulbul"),
            )

    app.state.prism_adapter = MockPrism()
    app.state.llm_adapter = MockLLM()
    app.state.tts_adapter = MockTTS()

    with TestClient(app) as client:
        res = client.post(
            "/api/voice/pre-spend-pause",
            data={
                "consent_acknowledged": "true",
                "monthly_budget_remaining_paise": "2400000",  # ₹24,000
                "text_input": "Should I buy ₹18,000 sneakers?",
                "language": "enhi",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["proposed_spend_paise"] == 1_800_000
        impact = body["deterministic_budget_impact"]
        assert impact["remaining_after_spend_paise"] == 600_000
        assert impact["pct_budget_consumed_display"] == "75.0%"
        assert body["prism_assessment"]["risk_level"] == "consider_waiting"
        assert body["audio_base64"] == "bW9jay1tcDM="
        assert body["fallback_used"] is False
        assert "does not intercept or block" in body["disclaimer"]
        assert [t["sarvam_product"] for t in body["telemetry"]] == [
            "prism",
            "105b",
            "bulbul",
        ]


def test_pre_spend_voice_degrades_gracefully_when_prism_and_bulbul_fail(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "voice_fail.db"))
    get_settings.cache_clear()
    app = create_app()

    class MockSTT:
        async def transcribe_audio(
            self, audio_bytes, *, filename="clip.webm", mime_type="audio/webm", language_code="unknown"
        ):
            return (
                STTTranscriptResult(
                    transcript="क्या मुझे ₹5,000 का phone cover लेना चाहिए?",
                    language_code="hi-IN",
                    language_probability=0.98,
                ),
                _dummy_usage("saaras"),
            )

    class FailingPrism:
        async def triage_finding(self, finding):
            return None, _dummy_usage("prism", status="timeout")

        async def triage_pre_spend(self, *, transcript, impact, language="enhi"):
            return None, _dummy_usage("prism", status="timeout")

    class FailingLLM:
        async def generate_guidance(self, finding, *, language="en-IN"):
            return None, _dummy_usage("105b", status="error")

        async def generate_pre_spend_reflection(self, *, transcript, impact, assessment, language="enhi"):
            return None, _dummy_usage("105b", status="error")

    class FailingTTS:
        async def synthesize_speech(self, text, *, language_code="enhi"):
            return None, _dummy_usage("bulbul", status="error")

    app.state.stt_adapter = MockSTT()
    app.state.prism_adapter = FailingPrism()
    app.state.llm_adapter = FailingLLM()
    app.state.tts_adapter = FailingTTS()

    with TestClient(app) as client:
        res = client.post(
            "/api/voice/pre-spend-pause",
            data={
                "consent_acknowledged": "true",
                "monthly_budget_remaining_paise": "1000000",  # ₹10,000
                "language": "auto",
            },
            files={"audio": ("pause.webm", b"webm-bytes", "audio/webm")},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["detected_language"] == "hi-IN"
        assert body["proposed_spend_paise"] == 500_000
        assert body["deterministic_budget_impact"]["remaining_after_spend_paise"] == 500_000
        assert body["prism_assessment"] is None
        assert body["audio_base64"] is None
        assert body["fallback_used"] is True
        assert "₹5,000.00" in body["guidance_text"]
        assert [t["sarvam_product"] for t in body["telemetry"]] == [
            "saaras",
            "prism",
            "105b",
            "bulbul",
        ]
