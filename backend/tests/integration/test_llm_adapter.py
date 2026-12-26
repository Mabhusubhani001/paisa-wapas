"""Integration & failure-simulation tests for SarvamLLMAdapter (Sarvam 105B)."""

import json
from types import SimpleNamespace
import httpx
from sarvamai.core.api_error import ApiError

from backend.engine.pharma_matcher import MANDATORY_PHARMA_DISCLAIMER
from backend.sarvam.adapters.llm_adapter import SarvamLLMAdapter
from backend.schemas.audit import (
    AuditFinding,
    DeterministicCalculation,
    RegulatoryReference,
)
from backend.schemas.common import Provenance


def _sample_finding(category: str = "bill_overcharge") -> AuditFinding:
    return AuditFinding(
        finding_id="finding-1",
        category=category,  # type: ignore[arg-type]
        title="Billed rate exceeds printed MRP: RENAL N 70G",
        verification_status="confirmed",
        observed_evidence=[
            Provenance(page_no=1, row_index=0, raw_text_redacted="RENAL N 70G | MRP 2590 | Rate 2680")
        ],
        extraction_status="validated",
        deterministic_calc=DeterministicCalculation(
            rule_id="rate_exceeds_mrp",
            rule_version="bill_math_v1.0",
            inputs={"mrp_paise": 259000, "billed_rate_paise": 268000},
            one_time_observed_paise=9000,
            explanation="Billed at Rs 2,680.00 against printed MRP Rs 2,590.00 (+Rs 90.00).",
        ),
        regulatory_basis=RegulatoryReference(
            source_key=None, verification_status="not_applicable"
        ),
        assumptions_and_limitations=["Confirm whether invoice discount offsets rate."],
    )


async def test_llm_adapter_parses_json_and_attaches_pharma_disclaimer(monkeypatch):
    class HappyChatClient:
        def __init__(self, **_kwargs):
            self.chat = self

        async def completions(self, **_kwargs):
            payload = {
                "summary_text": "You were billed Rs 90.00 above the printed MRP.",
                "user_action_steps": [
                    "Show the printed MRP on the pack to the store.",
                    "Ask for a corrected invoice or Rs 90.00 refund.",
                ],
                "draft_message": "Hi, item #1 on invoice A0028849 was billed at Rs 2,680 vs MRP Rs 2,590.",
            }
            return SimpleNamespace(
                usage=SimpleNamespace(prompt_tokens=150, completion_tokens=60),
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(content=json.dumps(payload), reasoning_content=None),
                    )
                ],
            )

    monkeypatch.setattr("backend.sarvam.adapters.llm_adapter.AsyncSarvamAI", HappyChatClient)
    adapter = SarvamLLMAdapter(api_key="test-key")

    guidance, usage = await adapter.generate_guidance(_sample_finding("bill_overcharge"))
    assert guidance is not None
    assert guidance.ai_generated is True
    assert "90.00" in guidance.summary_text
    assert len(guidance.user_action_steps) == 2
    assert guidance.draft_message is not None
    assert usage.status == "ok"
    assert usage.usage_source == "provider_reported"
    assert usage.input_units == 150
    assert usage.output_units == 60

    pharma_guidance, _ = await adapter.generate_guidance(_sample_finding("pharma_comparison"))
    assert pharma_guidance is not None
    assert pharma_guidance.disclaimer == MANDATORY_PHARMA_DISCLAIMER


async def test_llm_adapter_handles_content_none_and_failures_safely(monkeypatch):
    adapter = SarvamLLMAdapter(api_key="test-key")
    finding = _sample_finding()

    # 1. content=None with prose reasoning_content -> safe None fallback (never leaks reasoning prose)
    class ContentNoneClient:
        def __init__(self, **_kwargs):
            self.chat = self

        async def completions(self, **_kwargs):
            return SimpleNamespace(
                usage=SimpleNamespace(prompt_tokens=120, completion_tokens=500),
                choices=[
                    SimpleNamespace(
                        finish_reason="length",
                        message=SimpleNamespace(
                            content=None,
                            reasoning_content="Let me think step by step about this invoice...",
                        ),
                    )
                ],
            )

    monkeypatch.setattr("backend.sarvam.adapters.llm_adapter.AsyncSarvamAI", ContentNoneClient)
    g_none, u_none = await adapter.generate_guidance(finding)
    assert g_none is None
    assert u_none.status == "error"
    assert u_none.error_code == "empty_llm_content"

    # 2. Timeout
    class TimeoutClient:
        def __init__(self, **_kwargs):
            self.chat = self

        async def completions(self, **_kwargs):
            raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr("backend.sarvam.adapters.llm_adapter.AsyncSarvamAI", TimeoutClient)
    g_t, u_t = await adapter.generate_guidance(finding)
    assert g_t is None
    assert u_t.status == "timeout"

    # 3. HTTP 429 & 500
    class Error429Client:
        def __init__(self, **_kwargs):
            self.chat = self

        async def completions(self, **_kwargs):
            raise ApiError(status_code=429, body={"message": "rate limit"})

    monkeypatch.setattr("backend.sarvam.adapters.llm_adapter.AsyncSarvamAI", Error429Client)
    monkeypatch.setattr("backend.sarvam.adapters.llm_adapter.asyncio.sleep", _noop_sleep)
    g_429, u_429 = await adapter.generate_guidance(finding)
    assert g_429 is None
    assert u_429.error_code == "http_429"

    # 4. Malformed JSON
    class BadJsonClient:
        def __init__(self, **_kwargs):
            self.chat = self

        async def completions(self, **_kwargs):
            return SimpleNamespace(
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
                choices=[
                    SimpleNamespace(
                        finish_reason="stop",
                        message=SimpleNamespace(content="Here is my advice: {not json", reasoning_content=None),
                    )
                ],
            )

    monkeypatch.setattr("backend.sarvam.adapters.llm_adapter.AsyncSarvamAI", BadJsonClient)
    g_bad, u_bad = await adapter.generate_guidance(finding)
    assert g_bad is None
    assert u_bad.error_code == "malformed_llm_json"


async def _noop_sleep(_seconds: float) -> None:
    return None
