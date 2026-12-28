"""Adapter telemetry and cost-estimation schemas."""

from typing import Any, Literal
from pydantic import BaseModel, Field


class AdapterUsageRecord(BaseModel):
    """Telemetry record distinguishing provider-reported usage from local cost estimates."""

    sarvam_product: Literal["doc_ai", "prism", "105b", "saaras", "bulbul"]
    model_name: str
    latency_ms: int
    usage_source: Literal["provider_reported", "local_estimate"]
    provider_usage: dict[str, Any] | None = None
    input_units: int | None = None
    output_units: int | None = None
    estimated_cost_paise: int | None = None
    pricing_table_version: str
    status: Literal["ok", "timeout", "error", "fallback"]
    error_code: str | None = None


class TelemetryLogEntry(BaseModel):
    """Sanitized persisted telemetry entry returned to UI Telemetry Drawer."""

    id: int
    session_id: str | None = None
    sarvam_product: Literal["doc_ai", "prism", "105b", "saaras", "bulbul"]
    model_name: str
    latency_ms: int
    usage_source: Literal["provider_reported", "local_estimate"]
    input_units: int | None = None
    output_units: int | None = None
    estimated_cost_paise: int | None = None
    status: Literal["ok", "timeout", "error", "fallback"]
    error_code: str | None = None
    created_at: str


class ProductTelemetryAggregate(BaseModel):
    """Per-product call count, ok count, average latency, and estimated cost."""

    calls: int
    ok_calls: int
    avg_latency_ms: int
    estimated_cost_paise: int


class TelemetrySummaryResponse(BaseModel):
    """Aggregated telemetry and recent calls across all Sarvam AI adapters."""

    total_calls: int
    total_estimated_cost_paise: int
    by_product: dict[str, ProductTelemetryAggregate] = Field(default_factory=dict)
    recent_logs: list[TelemetryLogEntry] = Field(default_factory=list)
