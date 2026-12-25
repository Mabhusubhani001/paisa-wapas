"""Auditable financial finding and session schemas."""

from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, Field

from backend.schemas.common import (
    ExtractionStatus,
    Provenance,
    RedactionCheckStatus,
    VerificationStatus,
)


class DeterministicCalculation(BaseModel):
    """Deterministic Python math output (Zero LLM Math)."""

    rule_id: str
    rule_version: str
    inputs: dict[str, Any]
    one_time_observed_paise: int | None = None
    recurring_cycle_paise: int | None = None
    annualised_estimate_paise: int | None = None
    illustrative_sip_10yr_paise: int | None = None
    sip_assumption_note: str | None = None
    explanation: str


class PrismTriageResult(BaseModel):
    """Calibrated probability triage output from Sarvam Prism."""

    is_recoverable_prob: float = Field(..., ge=0.0, le=1.0)
    recommended_action: Literal[
        "review_cancel_mandate",
        "review_fee_inquiry",
        "verify_bill_math",
        "discuss_generic_option",
        "keep_or_ignore",
    ]
    action_confidence: float = Field(..., ge=0.0, le=1.0)
    urgency_score: str
    routing_score: float = Field(..., ge=0.0, le=1.0)
    routing_formula_version: str
    routing_bucket: Literal[
        "draft_ready_for_user_approval",
        "needs_user_confirmation",
        "low_priority_log",
    ]


class RecoveryGuidance(BaseModel):
    """AI-generated user-reviewable guidance draft."""

    ai_generated: Literal[True] = True
    summary_text: str
    user_action_steps: list[str] = Field(default_factory=list)
    draft_message: str | None = None
    disclaimer: str


class RegulatoryReference(BaseModel):
    """Grounded regulatory basis linked to docs/regulatory_sources.md."""

    source_key: str | None = None
    verification_status: Literal["verified", "unresolved", "not_applicable"]
    summary: str | None = None
    effective_date: date | None = None


class AuditFinding(BaseModel):
    """Single auditable finding separating evidence, math, AI triage, and law."""

    finding_id: str
    category: Literal["upi_autopay", "fee_review", "bill_overcharge", "pharma_comparison"]
    title: str
    verification_status: VerificationStatus
    observed_evidence: list[Provenance]
    extraction_status: ExtractionStatus
    deterministic_calc: DeterministicCalculation
    prism_triage: PrismTriageResult | None = None
    guidance_draft: RecoveryGuidance | None = None
    regulatory_basis: RegulatoryReference
    assumptions_and_limitations: list[str]


class AuditSummaryMetrics(BaseModel):
    """Separated aggregate totals in integer paise (never collapsed into one number)."""

    one_time_observed_total_paise: int = 0
    recurring_cycle_total_paise: int = 0
    annualised_estimate_total_paise: int = 0
    illustrative_sip_10yr_total_paise: int = 0
    finding_count: int = 0


class AuditSessionResponse(BaseModel):
    """Sanitized API response for an audit session."""

    session_id: str
    doc_type: str
    is_synthetic_demo: bool = False
    redaction_check_status: RedactionCheckStatus
    rule_bundle_version: str
    extraction_status: ExtractionStatus
    summary_metrics: AuditSummaryMetrics
    findings: list[AuditFinding]
    created_at: str
    expires_at: str
