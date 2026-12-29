"""Isolated Sarvam Prism (Decisions API) adapter and routing_v1 classifier."""

import asyncio
from decimal import Decimal, ROUND_HALF_UP
import time
from typing import Any, Literal

import httpx
from sarvamai import AsyncSarvamAI
from sarvamai.core.api_error import ApiError

from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import AuditFinding, PrismTriageResult
from backend.schemas.telemetry import AdapterUsageRecord
from backend.schemas.voice import PreSpendBudgetImpact, PreSpendPrismAssessment

PRISM_MODEL_NAME = "sarvam-prism"
ROUTING_FORMULA_VERSION = "routing_v1"
PRISM_PAISE_PER_1M_INPUT_TOKENS = 400  # Rs 4 / 1M input tokens, Rs 0 output
_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503})

RecommendedActionLiteral = Literal[
    "review_cancel_mandate",
    "review_fee_inquiry",
    "verify_bill_math",
    "discuss_generic_option",
    "keep_or_ignore",
]
RoutingBucketLiteral = Literal[
    "draft_ready_for_user_approval",
    "needs_user_confirmation",
    "low_priority_log",
]

_VALID_ACTIONS = frozenset(
    {
        "review_cancel_mandate",
        "review_fee_inquiry",
        "verify_bill_math",
        "discuss_generic_option",
        "keep_or_ignore",
    }
)

_VALID_PRE_SPEND_RISK = frozenset(
    {"low_impact", "consider_waiting", "high_budget_strain"}
)

_PRE_SPEND_QUESTIONS: dict[str, Any] = {
    "should_pause": {
        "type": "noul",
        "instructions": (
            "Should an Indian household user pause and reconsider before making this planned "
            "discretionary purchase or EMI commitment right now?"
        ),
        "criteria": {
            "true": "Consumes a large share of remaining budget, adds recurring EMI pressure, or appears discretionary/impulsive",
            "false": "Small routine amount with comfortable remaining monthly budget",
        },
    },
    "risk_level": {
        "type": "choice",
        "instructions": "Which budget impact category best fits this proposed spend?",
        "criteria": {
            "low_impact": "Minor expense well within remaining monthly budget",
            "consider_waiting": "Noticeable discretionary expense worth waiting 24 hours on",
            "high_budget_strain": "Consumes most/all remaining budget or adds risky monthly EMI load",
            "other": "Unclear or missing spend details",
        },
    },
    "pause_window": {
        "type": "score",
        "instructions": "Recommend a voluntary reflection window before proceeding.",
        "criteria": [
            "proceed_if_needed",
            "sleep_24h",
            "wait_next_paycheck",
            "skip_purchase",
        ],
    },
}

# Static question definitions (untrusted finding text only ever enters `state`).
_TRIAGE_QUESTIONS: dict[str, Any] = {
    "is_recoverable": {
        "type": "noul",
        "instructions": (
            "Is this financial finding actionable for an Indian household to save money "
            "or prevent an overcharge, rather than an essential routine expense or "
            "an item with insufficient data?"
        ),
        "criteria": {
            "true": "Actionable leak, duplicate, MRP/bill overcharge, reviewable fee, or verified generic alternative",
            "false": "Routine essential expense, minor rounding, or missing data where no saving can be claimed",
        },
    },
    "recommended_action": {
        "type": "choice",
        "instructions": "Which single user review action best fits this financial finding?",
        "criteria": {
            "review_cancel_mandate": "Recurring subscription or UPI autopay debit the user should review and consider cancelling",
            "review_fee_inquiry": "Bank or credit card fee charge worth checking or querying with the issuer",
            "verify_bill_math": "Invoice rate exceeding MRP, line arithmetic mismatch, grand-total error, or duplicate item to verify with merchant",
            "discuss_generic_option": "Medicine item with a verified 6-attribute Jan Aushadhi comparison to discuss with a doctor or pharmacist",
            "keep_or_ignore": "Likely essential, negligible, or lacks enough details to act on",
            "other": "None of the above or unclear",
        },
    },
    "urgency": {
        "type": "score",
        "instructions": "Rate how urgent it is for the user to review this finding.",
        "criteria": [
            "low_priority",
            "review_soon",
            "important",
            "immediate_attention",
        ],
    },
}


def compute_routing_decision(
    *,
    is_recoverable_prob: float,
    action_prob: float,
    raw_action: str,
    high_threshold: float = 0.90,
    mid_threshold: float = 0.50,
) -> tuple[RecommendedActionLiteral, float, RoutingBucketLiteral]:
    """Compute conservative routing_v1 score = min(is_recoverable_prob, action_prob)."""
    clamped_rec = max(0.0, min(1.0, float(is_recoverable_prob)))
    clamped_act = max(0.0, min(1.0, float(action_prob)))
    routing_score = round(min(clamped_rec, clamped_act), 6)

    if raw_action not in _VALID_ACTIONS:
        mapped_action: RecommendedActionLiteral = "keep_or_ignore"
    else:
        mapped_action = raw_action  # type: ignore[assignment]

    if raw_action == "other" or mapped_action == "keep_or_ignore" or routing_score < mid_threshold:
        bucket: RoutingBucketLiteral = "low_priority_log"
    elif routing_score >= high_threshold:
        bucket = "draft_ready_for_user_approval"
    else:
        bucket = "needs_user_confirmation"

    return mapped_action, routing_score, bucket


def _estimate_prism_cost_paise(input_tokens: int | None) -> int | None:
    if input_tokens is None or input_tokens < 0:
        return None
    paise = (
        Decimal(input_tokens) * Decimal(PRISM_PAISE_PER_1M_INPUT_TOKENS) / Decimal(1_000_000)
    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(paise)


def _build_sanitized_state(finding: AuditFinding) -> dict[str, Any]:
    calc = finding.deterministic_calc
    return {
        "category": finding.category,
        "title": sanitize_text_for_storage(finding.title),
        "verification_status": finding.verification_status,
        "extraction_status": finding.extraction_status,
        "rule_id": calc.rule_id,
        "one_time_observed_paise": calc.one_time_observed_paise,
        "recurring_cycle_paise": calc.recurring_cycle_paise,
        "annualised_estimate_paise": calc.annualised_estimate_paise,
        "explanation": sanitize_text_for_storage(calc.explanation),
        "assumptions": [sanitize_text_for_storage(a) for a in finding.assumptions_and_limitations[:3]],
    }


class SarvamPrismAdapter:
    """Async adapter wrapping Sarvam Prism (`client.decisions.create`)."""

    def __init__(
        self,
        api_key: str,
        *,
        high_threshold: float = 0.90,
        mid_threshold: float = 0.50,
        pricing_table_version: str = "2026-12-v1",
        connect_timeout: float = 10.0,
        read_timeout: float = 25.0,
    ) -> None:
        self._api_key = api_key
        self._high_threshold = high_threshold
        self._mid_threshold = mid_threshold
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
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error_code: str | None = None,
    ) -> AdapterUsageRecord:
        provider_usage = (
            {"input_tokens": input_tokens, "output_tokens": output_tokens or 0}
            if input_tokens is not None
            else None
        )
        return AdapterUsageRecord(
            sarvam_product="prism",
            model_name=PRISM_MODEL_NAME,
            latency_ms=latency_ms,
            usage_source="provider_reported" if provider_usage else "local_estimate",
            provider_usage=provider_usage,
            input_units=input_tokens,
            output_units=output_tokens,
            estimated_cost_paise=_estimate_prism_cost_paise(input_tokens),
            pricing_table_version=self._pricing_table_version,
            status=status,
            error_code=error_code,
        )

    async def _run_decisions(
        self,
        *,
        state: dict[str, Any],
        questions: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, int, int | None, int | None, str | None, Literal["ok", "timeout", "error"]]:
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
                        response = await client.decisions.create(
                            model=PRISM_MODEL_NAME,
                            state=state,
                            questions=questions,
                        )
                        break
                    except ApiError as api_err:
                        if api_err.status_code in _RETRYABLE_STATUS_CODES and attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        raise

                latency_ms = int((time.monotonic() - started) * 1000)
                if response is None or not getattr(response, "answers", None):
                    return None, latency_ms, None, None, "empty_prism_response", "error"

                usage_obj = getattr(response, "usage", None)
                input_tokens = getattr(usage_obj, "input_tokens", None)
                output_tokens = getattr(usage_obj, "output_tokens", 0)
                return response.answers, latency_ms, input_tokens, output_tokens, None, "ok"

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return None, int((time.monotonic() - started) * 1000), None, None, "timeout", "timeout"
        except ApiError as api_err:
            code = f"http_{api_err.status_code}" if api_err.status_code else "api_error"
            return None, int((time.monotonic() - started) * 1000), None, None, code, "error"
        except Exception:
            return None, int((time.monotonic() - started) * 1000), None, None, "unexpected_adapter_error", "error"

    async def triage_finding(
        self,
        finding: AuditFinding,
    ) -> tuple[PrismTriageResult | None, AdapterUsageRecord]:
        state = _build_sanitized_state(finding)
        answers, latency_ms, input_tokens, output_tokens, err_code, call_status = (
            await self._run_decisions(state=state, questions=_TRIAGE_QUESTIONS)
        )
        if answers is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status=call_status,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                error_code=err_code,
            )

        noul_ans = answers.get("is_recoverable")
        choice_ans = answers.get("recommended_action")
        score_ans = answers.get("urgency")

        if noul_ans is None or choice_ans is None or score_ans is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status="error",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                error_code="missing_question_answers",
            )

        is_rec_prob = float(getattr(noul_ans, "noul", 0.0))
        raw_choice = str(getattr(choice_ans, "choice", "other"))
        probs = getattr(choice_ans, "probabilities", {}) or {}
        # Threshold strictly on top probability, NOT rescaled confidence.
        action_prob = float(probs.get(raw_choice, 0.0))

        mapped_action, routing_score, bucket = compute_routing_decision(
            is_recoverable_prob=is_rec_prob,
            action_prob=action_prob,
            raw_action=raw_choice,
            high_threshold=self._high_threshold,
            mid_threshold=self._mid_threshold,
        )

        raw_score = float(getattr(score_ans, "score", 1.0))
        legend = getattr(score_ans, "legend", {}) or {}
        urgency_label = str(legend.get(str(round(raw_score)), "review_soon"))

        triage = PrismTriageResult(
            is_recoverable_prob=round(is_rec_prob, 6),
            recommended_action=mapped_action,
            action_confidence=round(action_prob, 6),
            urgency_score=urgency_label,
            routing_score=routing_score,
            routing_formula_version=ROUTING_FORMULA_VERSION,
            routing_bucket=bucket,
        )
        return triage, self._usage_record(
            latency_ms=latency_ms,
            status="ok",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def triage_pre_spend(
        self,
        *,
        transcript: str,
        impact: PreSpendBudgetImpact,
        language: str = "enhi",
    ) -> tuple[PreSpendPrismAssessment | None, AdapterUsageRecord]:
        state = {
            "language": language,
            "user_query": sanitize_text_for_storage(transcript),
            "monthly_budget_remaining_paise": impact.monthly_budget_remaining_paise,
            "proposed_spend_paise": impact.proposed_spend_paise,
            "remaining_after_spend_paise": impact.remaining_after_spend_paise,
            "pct_budget_consumed": impact.pct_budget_consumed_display,
            "is_recurring_emi": impact.is_recurring_emi,
            "deterministic_summary": impact.deterministic_summary,
        }
        answers, latency_ms, input_tokens, output_tokens, err_code, call_status = (
            await self._run_decisions(state=state, questions=_PRE_SPEND_QUESTIONS)
        )
        if answers is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status=call_status,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                error_code=err_code,
            )

        pause_ans = answers.get("should_pause")
        risk_ans = answers.get("risk_level")
        window_ans = answers.get("pause_window")
        if pause_ans is None or risk_ans is None or window_ans is None:
            return None, self._usage_record(
                latency_ms=latency_ms,
                status="error",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                error_code="missing_question_answers",
            )

        should_pause_prob = max(0.0, min(1.0, float(getattr(pause_ans, "noul", 0.0))))
        raw_risk = str(getattr(risk_ans, "choice", "consider_waiting"))
        probs = getattr(risk_ans, "probabilities", {}) or {}
        risk_conf = max(0.0, min(1.0, float(probs.get(raw_risk, 0.0))))

        if raw_risk not in _VALID_PRE_SPEND_RISK:
            risk_level = (
                "high_budget_strain"
                if should_pause_prob >= 0.75
                else "consider_waiting"
                if should_pause_prob >= 0.45
                else "low_impact"
            )
        else:
            risk_level = raw_risk  # type: ignore[assignment]

        raw_score = float(getattr(window_ans, "score", 1.0))
        legend = getattr(window_ans, "legend", {}) or {}
        window_label = str(legend.get(str(round(raw_score)), "sleep_24h"))

        # Prevent contradictory "Low Impact" label when Prism recommends waiting or >=50% pause probability.
        if risk_level == "low_impact" and (
            should_pause_prob >= self._mid_threshold
            or window_label in ("sleep_24h", "wait_next_paycheck", "skip_purchase")
        ):
            risk_level = "consider_waiting"

        return (
            PreSpendPrismAssessment(
                should_pause_prob=round(should_pause_prob, 6),
                risk_level=risk_level,
                risk_confidence=round(risk_conf, 6),
                recommended_pause_window=window_label,
            ),
            self._usage_record(
                latency_ms=latency_ms,
                status="ok",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            ),
        )
