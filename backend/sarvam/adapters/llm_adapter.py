"""Isolated Sarvam 105B adapter for grounded plain-language guidance drafts."""

import asyncio
import json
import time
from typing import Any, Literal

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.core.api_error import ApiError

from backend.engine.pharma_matcher import MANDATORY_PHARMA_DISCLAIMER
from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import AuditFinding, RecoveryGuidance
from backend.schemas.telemetry import AdapterUsageRecord

LLM_MODEL_NAME = "sarvam-105b"
_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503})
_DEFAULT_DISCLAIMER = (
    "AI-generated explanation for user review only — not legal or financial advice. "
    "PaisaWapas never sends messages or changes mandates automatically."
)

_SYSTEM_PROMPT = (
    "You are PaisaWapas's financial clarity assistant for Indian households. "
    "Respond ONLY with a valid JSON object containing exactly three keys: "
    "'summary_text' (string, 1-2 plain sentences), "
    "'user_action_steps' (array of 2-4 concise imperative strings), and "
    "'draft_message' (string or null — an editable message/checklist the user can manually send or ask; null if not applicable). "
    "STRICT RULES: "
    "1) Never compute, invent, or change any rupee amounts, percentages, dates, or counts; repeat only numbers provided in the input JSON. "
    "2) Never invent RBI/NPCI/NPPA circular numbers or claim a charge is illegal. "
    "3) For medicine comparisons, never recommend changing/stopping medication; only suggest discussing the reference option with a prescribing doctor or licensed pharmacist. "
    "4) Keep tone calm, practical, and tailored to the requested language."
)


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _build_grounding_payload(finding: AuditFinding, language: str) -> dict[str, Any]:
    calc = finding.deterministic_calc
    return {
        "target_language": language,
        "category": finding.category,
        "title": sanitize_text_for_storage(finding.title),
        "verification_status": finding.verification_status,
        "deterministic_explanation": sanitize_text_for_storage(calc.explanation),
        "regulatory_note": sanitize_text_for_storage(
            finding.regulatory_basis.summary or "No statutory basis cited."
        ),
        "assumptions": [
            sanitize_text_for_storage(a) for a in finding.assumptions_and_limitations[:4]
        ],
    }


def _parse_guidance_json(raw_text: str, category: str) -> RecoveryGuidance | None:
    cleaned = _strip_code_fences(raw_text)
    if not cleaned:
        return None
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    summary = sanitize_text_for_storage(str(data.get("summary_text") or "").strip())
    if not summary:
        return None

    raw_steps = data.get("user_action_steps")
    steps: list[str] = []
    if isinstance(raw_steps, list):
        for step in raw_steps[:5]:
            s = sanitize_text_for_storage(str(step or "").strip())
            if s:
                steps.append(s)

    raw_draft = data.get("draft_message")
    draft = (
        sanitize_text_for_storage(str(raw_draft).strip())
        if isinstance(raw_draft, str) and raw_draft.strip()
        else None
    )

    disclaimer = (
        MANDATORY_PHARMA_DISCLAIMER
        if category == "pharma_comparison"
        else _DEFAULT_DISCLAIMER
    )
    return RecoveryGuidance(
        ai_generated=True,
        summary_text=summary,
        user_action_steps=steps,
        draft_message=draft,
        disclaimer=disclaimer,
    )


class SarvamLLMAdapter:
    """Async adapter wrapping Sarvam 105B chat completions for grounded guidance."""

    def __init__(
        self,
        api_key: str,
        *,
        model_name: str = LLM_MODEL_NAME,
        pricing_table_version: str = "2026-12-v1",
        connect_timeout: float = 10.0,
        read_timeout: float = 35.0,
    ) -> None:
        self._api_key = api_key
        self._model_name = model_name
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
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        error_code: str | None = None,
    ) -> AdapterUsageRecord:
        provider_usage = (
            {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": (prompt_tokens or 0) + (completion_tokens or 0),
            }
            if prompt_tokens is not None or completion_tokens is not None
            else None
        )
        return AdapterUsageRecord(
            sarvam_product="105b",
            model_name=self._model_name,
            latency_ms=latency_ms,
            usage_source="provider_reported" if provider_usage else "local_estimate",
            provider_usage=provider_usage,
            input_units=prompt_tokens,
            output_units=completion_tokens,
            estimated_cost_paise=None,
            pricing_table_version=self._pricing_table_version,
            status=status,
            error_code=error_code,
        )

    async def generate_guidance(
        self,
        finding: AuditFinding,
        *,
        language: str = "en-IN",
    ) -> tuple[RecoveryGuidance | None, AdapterUsageRecord]:
        started = time.monotonic()
        if not self._api_key or self._api_key == "your_sarvam_api_key_here":
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                error_code="missing_api_key",
            )

        grounding_json = json.dumps(
            _build_grounding_payload(finding, language),
            ensure_ascii=False,
        )
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"Verified finding facts:\n{grounding_json}"},
        ]

        try:
            async with httpx.AsyncClient(timeout=self._timeout) as http_client:
                client = AsyncSarvamAI(
                    api_subscription_key=self._api_key,
                    httpx_client=http_client,
                )

                response = None
                for attempt in range(2):
                    try:
                        response = await client.chat.completions(
                            model=self._model_name,
                            messages=messages,  # type: ignore[arg-type]
                            temperature=0.2,
                            max_tokens=700,
                            reasoning_effort=None,
                            response_format={"type": "json_object"},
                        )
                        break
                    except ApiError as api_err:
                        if api_err.status_code in _RETRYABLE_STATUS_CODES and attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        raise

                latency_ms = int((time.monotonic() - started) * 1000)
                if response is None or not getattr(response, "choices", None):
                    return None, self._usage_record(
                        latency_ms=latency_ms,
                        status="error",
                        error_code="empty_chat_choices",
                    )

                usage_obj = getattr(response, "usage", None)
                prompt_toks = getattr(usage_obj, "prompt_tokens", None)
                comp_toks = getattr(usage_obj, "completion_tokens", None)

                msg = response.choices[0].message
                content = getattr(msg, "content", None)
                # Guard against Sarvam 105B content=None trap when reasoning consumes budget.
                if not isinstance(content, str) or not content.strip():
                    reasoning_fallback = getattr(msg, "reasoning_content", None)
                    if isinstance(reasoning_fallback, str):
                        parsed_from_reasoning = _parse_guidance_json(
                            reasoning_fallback, finding.category
                        )
                        if parsed_from_reasoning is not None:
                            return parsed_from_reasoning, self._usage_record(
                                latency_ms=latency_ms,
                                status="ok",
                                prompt_tokens=prompt_toks,
                                completion_tokens=comp_toks,
                            )
                    return None, self._usage_record(
                        latency_ms=latency_ms,
                        status="error",
                        prompt_tokens=prompt_toks,
                        completion_tokens=comp_toks,
                        error_code="empty_llm_content",
                    )

                guidance = _parse_guidance_json(content, finding.category)
                if guidance is None:
                    return None, self._usage_record(
                        latency_ms=latency_ms,
                        status="error",
                        prompt_tokens=prompt_toks,
                        completion_tokens=comp_toks,
                        error_code="malformed_llm_json",
                    )

                return guidance, self._usage_record(
                    latency_ms=latency_ms,
                    status="ok",
                    prompt_tokens=prompt_toks,
                    completion_tokens=comp_toks,
                )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="timeout",
                error_code="timeout",
            )
        except ApiError as api_err:
            code = f"http_{api_err.status_code}" if api_err.status_code else "api_error"
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                error_code=code,
            )
        except Exception:
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                error_code="unexpected_adapter_error",
            )
