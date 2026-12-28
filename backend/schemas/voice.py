"""Pydantic v2 schemas for Vernacular Pre-Spend Pause Assistant."""

from typing import Literal
from pydantic import BaseModel, Field

from backend.schemas.telemetry import AdapterUsageRecord


class STTTranscriptResult(BaseModel):
    """Normalized transcription result returned by Saaras STT adapter."""

    transcript: str
    language_code: str
    language_probability: float | None = None


class TTSAudioResult(BaseModel):
    """Synthesized audio payload returned by Bulbul TTS adapter."""

    audio_base64: str
    mime_type: str = "audio/mpeg"
    speaker: str
    language_code: str


class PreSpendBudgetImpact(BaseModel):
    """Deterministic Python budget runway and opportunity-cost calculation."""

    rule_version: str = "pre_spend_v1.0"
    monthly_budget_remaining_paise: int
    proposed_spend_paise: int | None = None
    spend_source: Literal["explicit_override", "transcript_parsed", "not_detected"]
    remaining_after_spend_paise: int | None = None
    pct_budget_consumed_bps: int | None = None
    pct_budget_consumed_display: str | None = None
    is_recurring_emi: bool = False
    illustrative_10yr_opportunity_cost_paise: int | None = None
    opportunity_cost_assumption_note: str | None = None
    deterministic_summary: str


class PreSpendPrismAssessment(BaseModel):
    """Calibrated spending-impact risk triage from Sarvam Prism."""

    should_pause_prob: float = Field(..., ge=0.0, le=1.0)
    risk_level: Literal["low_impact", "consider_waiting", "high_budget_strain"]
    risk_confidence: float = Field(..., ge=0.0, le=1.0)
    recommended_pause_window: str


class PreSpendResponse(BaseModel):
    """Complete auditable response for voluntary pre-spend pause reflection."""

    transcript: str
    detected_language: str
    proposed_spend_paise: int | None = None
    deterministic_budget_impact: PreSpendBudgetImpact
    prism_assessment: PreSpendPrismAssessment | None = None
    guidance_text: str
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    fallback_used: bool = False
    disclaimer: str
    telemetry: list[AdapterUsageRecord] = Field(default_factory=list)
    latency_ms: int


class AudioBriefResponse(BaseModel):
    """Vernacular Family Audio Brief response for an audit session."""

    session_id: str
    language: str
    brief_text: str
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    fallback_used: bool = False
    disclaimer: str
    telemetry: list[AdapterUsageRecord] = Field(default_factory=list)
