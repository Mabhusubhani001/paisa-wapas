"""Adapter telemetry and cost-estimation schemas."""

from typing import Any, Literal
from pydantic import BaseModel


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
