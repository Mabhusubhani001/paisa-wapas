"""Isolated Sarvam 105B adapter for grounded plain-language guidance drafts."""

import asyncio
import json
import time
from typing import Any, Literal

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.core.api_error import ApiError

from backend.engine.money import paise_to_rupees_str
from backend.engine.pharma_matcher import MANDATORY_PHARMA_DISCLAIMER
from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import AuditFinding, AuditSessionResponse, RecoveryGuidance
from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import PreSpendBudgetImpact, PreSpendPrismAssessment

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


_LANGUAGE_LABELS: dict[str, str] = {
    "en-IN": "Indian English",
    "hi-IN": "Hindi (Devanagari script)",
    "enhi": "Hindi-English Hinglish (conversational Hindi in Devanagari script with everyday English words like budget, UPI, EMI in Latin — NOT Marathi)",
    "hinglish": "Hindi-English Hinglish (conversational Hindi in Devanagari script with everyday English words like budget, UPI, EMI in Latin — NOT Marathi)",
    "te-IN": "Telugu (Telugu script)",
    "ta-IN": "Tamil (Tamil script)",
    "bn-IN": "Bengali (Bengali script)",
    "mr-IN": "Marathi (Devanagari script)",
    "kn-IN": "Kannada (Kannada script)",
    "gu-IN": "Gujarati (Gujarati script)",
    "pa-IN": "Punjabi (Gurmukhi script)",
    "ml-IN": "Malayalam (Malayalam script)",
    "od-IN": "Odia (Odia script)",
}

_AUDIO_BRIEF_PROMPT = (
    "You are PaisaWapas's family financial clarity assistant for Indian households. "
    "Respond ONLY with a valid JSON object containing one key: 'brief_text' (string, 2-4 concise spoken-friendly sentences summarizing the audit). "
    "STRICT RULES: "
    "1) Quote ONLY the exact rupee totals and counts present in the input JSON; never invent amounts and never mention ₹0.00 metrics that are omitted. "
    "2) Clearly distinguish verified one-time discrepancies vs recurring patterns vs illustrative 10-year projections (say 'illustrative' / 'not guaranteed') when present. "
    "3) If 'has_pharma_comparison' is true, include a brief reminder to consult a doctor or licensed pharmacist before changing medicines. "
    "4) For Indian languages (hi-IN, te-IN, ta-IN, bn-IN, mr-IN, kn-IN, gu-IN, pa-IN, ml-IN, od-IN, or enhi code-mix), write Indic words in native script with common finance terms (UPI, bill, MRP, SIP) natural for text-to-speech, and keep under 550 characters without markdown or emojis."
)

_PRE_SPEND_PROMPT = (
    "You are PaisaWapas's calm vernacular Pre-Spend Pause Assistant for Indian households. "
    "Respond ONLY with a valid JSON object containing exactly one key: 'guidance_text' (string, 2-3 short spoken-friendly sentences ending with one gentle pause question). "
    "STRICT RULES: "
    "1) Never invent or change any rupee amounts, percentages, or projections; use ONLY the exact figures from the input JSON. "
    "2) Never shame or lecture the user, and never claim PaisaWapas blocks or stops UPI/bank payments. "
    "3) For Indian languages (hi-IN, te-IN, ta-IN, bn-IN, mr-IN, kn-IN, gu-IN, pa-IN, ml-IN, od-IN, or enhi code-mix), write Indic words in native script while keeping common English finance words (budget, EMI, SIP, UPI) natural so text-to-speech pronounces clearly. "
    "4) Keep response under 450 characters and avoid markdown, emojis, or SSML tags."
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

    async def _run_chat_completion(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int = 700,
    ) -> tuple[str | None, int, int | None, int | None, str | None, Literal["ok", "timeout", "error"]]:
        started = time.monotonic()
        if not self._api_key or self._api_key == "your_sarvam_api_key_here":
            return None, int((time.monotonic() - started) * 1000), None, None, "missing_api_key", "error"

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
                            max_tokens=max_tokens,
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
                    return None, latency_ms, None, None, "empty_chat_choices", "error"

                usage_obj = getattr(response, "usage", None)
                prompt_toks = getattr(usage_obj, "prompt_tokens", None)
                comp_toks = getattr(usage_obj, "completion_tokens", None)

                msg = response.choices[0].message
                content = getattr(msg, "content", None)
                if isinstance(content, str) and content.strip():
                    return content, latency_ms, prompt_toks, comp_toks, None, "ok"

                # Guard against Sarvam 105B content=None trap when reasoning consumes budget.
                reasoning_fallback = getattr(msg, "reasoning_content", None)
                if isinstance(reasoning_fallback, str) and reasoning_fallback.strip():
                    cleaned_reasoning = _strip_code_fences(reasoning_fallback)
                    try:
                        parsed_reasoning = json.loads(cleaned_reasoning)
                        if isinstance(parsed_reasoning, dict):
                            return reasoning_fallback, latency_ms, prompt_toks, comp_toks, None, "ok"
                    except json.JSONDecodeError:
                        pass

                return None, latency_ms, prompt_toks, comp_toks, "empty_llm_content", "error"

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return None, int((time.monotonic() - started) * 1000), None, None, "timeout", "timeout"
        except ApiError as api_err:
            code = f"http_{api_err.status_code}" if api_err.status_code else "api_error"
            return None, int((time.monotonic() - started) * 1000), None, None, code, "error"
        except Exception:
            return None, int((time.monotonic() - started) * 1000), None, None, "unexpected_adapter_error", "error"

    async def generate_guidance(
        self,
        finding: AuditFinding,
        *,
        language: str = "en-IN",
    ) -> tuple[RecoveryGuidance | None, AdapterUsageRecord]:
        grounding_json = json.dumps(
            _build_grounding_payload(finding, language),
            ensure_ascii=False,
        )
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"Verified finding facts:\n{grounding_json}"},
        ]

        raw_content, latency_ms, prompt_toks, comp_toks, err_code, call_status = (
            await self._run_chat_completion(messages=messages, max_tokens=700)
        )
        if raw_content is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status=call_status,
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code=err_code,
            )

        guidance = _parse_guidance_json(raw_content, finding.category)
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

    async def generate_pre_spend_reflection(
        self,
        *,
        transcript: str,
        impact: PreSpendBudgetImpact,
        assessment: PreSpendPrismAssessment | None,
        language: str = "enhi",
    ) -> tuple[str | None, AdapterUsageRecord]:
        payload: dict[str, Any] = {
            "target_language": _LANGUAGE_LABELS.get(language, language),
            "user_thought": sanitize_text_for_storage(transcript),
            "remaining_budget": paise_to_rupees_str(impact.monthly_budget_remaining_paise),
            "proposed_spend": (
                paise_to_rupees_str(impact.proposed_spend_paise)
                if impact.proposed_spend_paise is not None
                else None
            ),
            "remaining_after_spend": (
                paise_to_rupees_str(impact.remaining_after_spend_paise)
                if impact.remaining_after_spend_paise is not None
                else None
            ),
            "pct_budget_consumed": impact.pct_budget_consumed_display,
            "illustrative_10yr_opportunity_cost": (
                paise_to_rupees_str(impact.illustrative_10yr_opportunity_cost_paise)
                if impact.illustrative_10yr_opportunity_cost_paise is not None
                else None
            ),
            "deterministic_summary": impact.deterministic_summary,
            "prism_assessment": assessment.model_dump() if assessment else None,
        }
        messages = [
            {"role": "system", "content": _PRE_SPEND_PROMPT},
            {
                "role": "user",
                "content": f"Verified budget impact facts:\n{json.dumps(payload, ensure_ascii=False)}",
            },
        ]

        raw_content, latency_ms, prompt_toks, comp_toks, err_code, call_status = (
            await self._run_chat_completion(messages=messages, max_tokens=400)
        )
        if raw_content is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status=call_status,
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code=err_code,
            )

        cleaned = _strip_code_fences(raw_content)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            parsed = None

        if not isinstance(parsed, dict):
            return None, self._usage_record(
                latency_ms=latency_ms,
                status="error",
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code="malformed_llm_json",
            )

        guidance_text = sanitize_text_for_storage(
            str(parsed.get("guidance_text") or "").strip()
        )
        if not guidance_text:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status="error",
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code="empty_guidance_text",
            )

        return guidance_text, self._usage_record(
            latency_ms=latency_ms,
            status="ok",
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
        )

    async def generate_audio_brief(
        self,
        *,
        session: AuditSessionResponse,
        language: str = "enhi",
    ) -> tuple[str | None, AdapterUsageRecord]:
        summary = session.summary_metrics
        top_titles = [
            sanitize_text_for_storage(f.title) for f in session.findings[:3]
        ]
        has_pharma = any(f.category == "pharma_comparison" for f in session.findings)
        payload: dict[str, Any] = {
            "target_language": _LANGUAGE_LABELS.get(language, language),
            "doc_type": session.doc_type,
            "extraction_status": session.extraction_status,
            "finding_count": summary.finding_count,
            "top_findings": top_titles,
            "has_pharma_comparison": has_pharma,
        }
        if summary.one_time_observed_total_paise > 0:
            payload["one_time_observed_total"] = paise_to_rupees_str(
                summary.one_time_observed_total_paise
            )
        if summary.recurring_cycle_total_paise > 0:
            payload["recurring_cycle_total"] = paise_to_rupees_str(
                summary.recurring_cycle_total_paise
            )
        if summary.annualised_estimate_total_paise > 0:
            payload["annualised_estimate_total"] = paise_to_rupees_str(
                summary.annualised_estimate_total_paise
            )
        if summary.illustrative_sip_10yr_total_paise > 0:
            payload["illustrative_sip_10yr_total"] = paise_to_rupees_str(
                summary.illustrative_sip_10yr_total_paise
            )
        messages = [
            {"role": "system", "content": _AUDIO_BRIEF_PROMPT},
            {
                "role": "user",
                "content": f"Verified deterministic audit summary:\n{json.dumps(payload, ensure_ascii=False)}",
            },
        ]

        raw_content, latency_ms, prompt_toks, comp_toks, err_code, call_status = (
            await self._run_chat_completion(messages=messages, max_tokens=450)
        )
        if raw_content is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status=call_status,
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code=err_code,
            )

        cleaned = _strip_code_fences(raw_content)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            parsed = None

        if not isinstance(parsed, dict):
            return None, self._usage_record(
                latency_ms=latency_ms,
                status="error",
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code="malformed_llm_json",
            )

        brief_text = sanitize_text_for_storage(
            str(parsed.get("brief_text") or "").strip()
        )
        if not brief_text:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status="error",
                prompt_tokens=prompt_toks,
                completion_tokens=comp_toks,
                error_code="empty_brief_text",
            )

        return brief_text, self._usage_record(
            latency_ms=latency_ms,
            status="ok",
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
        )
