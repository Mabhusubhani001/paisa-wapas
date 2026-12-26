"""Integration & failure-simulation tests for SarvamPrismAdapter and routing_v1."""

from types import SimpleNamespace
import httpx
from sarvamai.core.api_error import ApiError

from backend.sarvam.adapters.prism_adapter import (
    ROUTING_FORMULA_VERSION,
    SarvamPrismAdapter,
    compute_routing_decision,
)
from backend.schemas.audit import (
    AuditFinding,
    DeterministicCalculation,
    RegulatoryReference,
)
from backend.schemas.common import Provenance


def _sample_finding(title: str = "Recurring monthly debit: Netflix Com") -> AuditFinding:
    return AuditFinding(
        finding_id="autopay-monthly-test1",
        category="upi_autopay",
        title=title,
        verification_status="probable",
        observed_evidence=[
            Provenance(page_no=1, row_index=0, raw_text_redacted="UPI/NETFLIX/499")
        ],
        extraction_status="validated",
        deterministic_calc=DeterministicCalculation(
            rule_id="recurring_debit_cadence",
            rule_version="recurrence_v1.0",
            inputs={"cycle_amount_paise": 49900},
            recurring_cycle_paise=49900,
            annualised_estimate_paise=598800,
            illustrative_sip_10yr_paise=11501934,
            explanation="Observed 3 monthly debits of Rs 499.00.",
        ),
        regulatory_basis=RegulatoryReference(
            source_key=None, verification_status="not_applicable"
        ),
        assumptions_and_limitations=["Statement pattern only."],
    )


def test_routing_v1_formula_and_threshold_buckets():
    # High confidence (>= 0.90) -> draft_ready_for_user_approval
    act, score, bucket = compute_routing_decision(
        is_recoverable_prob=0.94,
        action_prob=0.91,
        raw_action="review_cancel_mandate",
    )
    assert act == "review_cancel_mandate"
    assert score == 0.91
    assert bucket == "draft_ready_for_user_approval"

    # Mid confidence (min = 0.72) -> needs_user_confirmation
    act2, score2, bucket2 = compute_routing_decision(
        is_recoverable_prob=0.96,
        action_prob=0.72,
        raw_action="verify_bill_math",
    )
    assert score2 == 0.72
    assert bucket2 == "needs_user_confirmation"

    # Below 0.50 -> low_priority_log
    _, score3, bucket3 = compute_routing_decision(
        is_recoverable_prob=0.45,
        action_prob=0.92,
        raw_action="review_fee_inquiry",
    )
    assert score3 == 0.45
    assert bucket3 == "low_priority_log"

    # Explicit "other" fallback always routes to keep_or_ignore / low_priority_log
    act4, _, bucket4 = compute_routing_decision(
        is_recoverable_prob=0.95,
        action_prob=0.95,
        raw_action="other",
    )
    assert act4 == "keep_or_ignore"
    assert bucket4 == "low_priority_log"


async def test_prism_adapter_uses_top_probability_not_rescaled_confidence(monkeypatch):
    captured: dict = {}

    class HappyPrismClient:
        def __init__(self, **_kwargs):
            self.decisions = self

        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                model="sarvam-prism",
                usage=SimpleNamespace(input_tokens=220, output_tokens=0),
                answers={
                    "is_recoverable": SimpleNamespace(type="noul", noul=0.95),
                    "recommended_action": SimpleNamespace(
                        type="choice",
                        choice="review_cancel_mandate",
                        # Deliberately different rescaled confidence vs probabilities[choice]
                        confidence=0.99,
                        probabilities={"review_cancel_mandate": 0.84, "other": 0.16},
                    ),
                    "urgency": SimpleNamespace(
                        type="score",
                        score=2.1,
                        confidence=0.7,
                        legend={"0": "low_priority", "1": "review_soon", "2": "important", "3": "immediate_attention"},
                        probabilities={"2": 0.7},
                    ),
                },
            )

    monkeypatch.setattr("backend.sarvam.adapters.prism_adapter.AsyncSarvamAI", HappyPrismClient)
    adapter = SarvamPrismAdapter(api_key="test-key")
    finding = _sample_finding("Recurring PAN ABCDE1234F debit")
    triage, usage = await adapter.triage_finding(finding)

    assert triage is not None
    assert triage.routing_formula_version == ROUTING_FORMULA_VERSION
    assert triage.action_confidence == 0.84  # top probability, NOT 0.99
    assert triage.routing_score == 0.84
    assert triage.routing_bucket == "needs_user_confirmation"
    assert triage.urgency_score == "important"
    assert usage.status == "ok"
    assert usage.usage_source == "provider_reported"
    assert "ABCDE1234F" not in str(captured["state"])
    assert "Netflix" not in str(captured["questions"])


async def test_prism_adapter_failure_simulations(monkeypatch):
    adapter = SarvamPrismAdapter(api_key="test-key")
    finding = _sample_finding()

    class TimeoutClient:
        def __init__(self, **_kwargs):
            self.decisions = self

        async def create(self, **_kwargs):
            raise httpx.ReadTimeout("simulated timeout")

    monkeypatch.setattr("backend.sarvam.adapters.prism_adapter.AsyncSarvamAI", TimeoutClient)
    triage_t, usage_t = await adapter.triage_finding(finding)
    assert triage_t is None
    assert usage_t.status == "timeout"

    class Http429Client:
        def __init__(self, **_kwargs):
            self.decisions = self

        async def create(self, **_kwargs):
            raise ApiError(status_code=429, body={"message": "rate limit"})

    monkeypatch.setattr("backend.sarvam.adapters.prism_adapter.AsyncSarvamAI", Http429Client)
    monkeypatch.setattr("backend.sarvam.adapters.prism_adapter.asyncio.sleep", _noop_sleep)
    triage_429, usage_429 = await adapter.triage_finding(finding)
    assert triage_429 is None
    assert usage_429.error_code == "http_429"

    class Http500Client:
        def __init__(self, **_kwargs):
            self.decisions = self

        async def create(self, **_kwargs):
            raise ApiError(status_code=500, body={"message": "internal error"})

    monkeypatch.setattr("backend.sarvam.adapters.prism_adapter.AsyncSarvamAI", Http500Client)
    triage_500, usage_500 = await adapter.triage_finding(finding)
    assert triage_500 is None
    assert usage_500.error_code == "http_500"

    class MalformedClient:
        def __init__(self, **_kwargs):
            self.decisions = self

        async def create(self, **_kwargs):
            return SimpleNamespace(answers={}, usage=None)

    monkeypatch.setattr("backend.sarvam.adapters.prism_adapter.AsyncSarvamAI", MalformedClient)
    triage_bad, usage_bad = await adapter.triage_finding(finding)
    assert triage_bad is None
    assert usage_bad.error_code == "empty_prism_response"


async def _noop_sleep(_seconds: float) -> None:
    return None
