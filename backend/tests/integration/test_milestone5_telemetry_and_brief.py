"""Integration tests for Milestone 5 telemetry endpoint and Family Audio Brief."""

from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import create_app
from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import TTSAudioResult


def _mock_usage(product: str, *, latency_ms: int = 120, status: str = "ok") -> AdapterUsageRecord:
    return AdapterUsageRecord(
        sarvam_product=product,  # type: ignore[arg-type]
        model_name=f"{product}-test",
        latency_ms=latency_ms,
        usage_source="provider_reported" if product == "105b" else "local_estimate",
        input_units=100,
        output_units=50,
        estimated_cost_paise=2,
        pricing_table_version="2026-12-v1",
        status=status,  # type: ignore[arg-type]
        error_code=None if status == "ok" else "simulated_error",
    )


def test_audio_brief_and_telemetry_aggregation_work_and_degrade_safely(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "m5.db"))
    get_settings.cache_clear()
    app = create_app()

    class MockLLM:
        async def generate_guidance(self, finding, *, language="en-IN"):
            return None, _mock_usage("105b")

        async def generate_pre_spend_reflection(
            self, *, transcript, impact, assessment, language="enhi"
        ):
            return None, _mock_usage("105b")

        async def generate_audio_brief(self, *, session, language="enhi"):
            return (
                "आपकी kirana bill जांच में ₹265.00 का फर्क मिला है। कृपया store receipt से मिलान करें।",
                _mock_usage("105b", latency_ms=210),
            )

    class MockTTS:
        async def synthesize_speech(self, text, *, language_code="enhi"):
            return (
                TTSAudioResult(
                    audio_base64="bW9jay1icmllZg==",
                    mime_type="audio/mpeg",
                    speaker="simran_enhi_customer",
                    language_code="hi-IN",
                ),
                _mock_usage("bulbul", latency_ms=340),
            )

    app.state.llm_adapter = MockLLM()
    app.state.tts_adapter = MockTTS()

    with TestClient(app) as client:
        demo_res = client.post("/api/audit/demo/kirana_bill_synthetic")
        assert demo_res.status_code == 200
        session_id = demo_res.json()["session"]["session_id"]

        brief_res = client.post(
            f"/api/sessions/{session_id}/audio-brief",
            json={"language": "enhi"},
        )
        assert brief_res.status_code == 200
        brief_body = brief_res.json()
        assert brief_body["session_id"] == session_id
        assert brief_body["audio_base64"] == "bW9jay1icmllZg=="
        assert brief_body["fallback_used"] is False
        assert [t["sarvam_product"] for t in brief_body["telemetry"]] == ["105b", "bulbul"]

        telem_res = client.get("/api/telemetry?limit=10")
        assert telem_res.status_code == 200
        telem = telem_res.json()
        assert telem["total_calls"] == 2
        assert telem["total_estimated_cost_paise"] == 4
        assert telem["by_product"]["105b"]["calls"] == 1
        assert telem["by_product"]["bulbul"]["avg_latency_ms"] == 340
        assert len(telem["recent_logs"]) == 2

        # Simulate TTS failure -> deterministic/105b text still returned with fallback_used=True
        class BrokenTTS:
            async def synthesize_speech(self, text, *, language_code="enhi"):
                return None, _mock_usage("bulbul", latency_ms=99, status="error")

        app.state.tts_adapter = BrokenTTS()
        fallback_res = client.post(
            f"/api/sessions/{session_id}/audio-brief",
            json={"language": "en-IN"},
        )
        assert fallback_res.status_code == 200
        fb = fallback_res.json()
        assert fb["audio_base64"] is None
        assert fb["fallback_used"] is True
        assert "₹265.00" in fb["brief_text"]
