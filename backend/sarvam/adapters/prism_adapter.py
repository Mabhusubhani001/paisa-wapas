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

    async def triage_finding(
        self,
        finding: AuditFinding,
    ) -> tuple[PrismTriageResult | None, AdapterUsageRecord]:
        started = time.monotonic()
        if not self._api_key or self._api_key == "your_sarvam_api_key_here":
            return None, self._usage_record(
                latency_ms=int((time.monotonic() - started) * 1000),
                status="error",
                error_code="missing_api_key",
            )

        state = _build_sanitized_state(finding)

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
                            questions=_TRIAGE_QUESTIONS,
                        )
                        break
                    except ApiError as api_err:
                        if api_err.status_code in _RETRYABLE_STATUS_CODES and attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        raise

                latency_ms = int((time.monotonic() - started) * 1000)
                if response is None or not getattr(response, "answers", None):
                    return None, self._usage_record(
                        latency_ms=latency_ms,
                        status="error",
                        error_code="empty_prism_response",
                    )

                usage_obj = getattr(response, "usage", None)
                input_tokens = getattr(usage_obj, "input_tokens", None)
                output_tokens = getattr(usage_obj, "output_tokens", 0)

                answers = response.answers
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
