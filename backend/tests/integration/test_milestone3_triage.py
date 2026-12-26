"""Integration tests for Milestone 3 Prism routing_v1, 105B gating, and HITL confirmation."""

from fastapi.testclient import TestClient

from backend.api.rate_limit import SlidingWindowRateLimiter
from backend.config import get_settings
from backend.main import create_app
from backend.schemas.audit import AuditFinding, PrismTriageResult, RecoveryGuidance
from backend.schemas.telemetry import AdapterUsageRecord


class FakePrismRouter:
    """Routes findings into all 3 routing_v1 buckets deterministically."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def triage_finding(
        self, finding: AuditFinding
    ) -> tuple[PrismTriageResult | None, AdapterUsageRecord]:
        if self.fail:
            return None, AdapterUsageRecord(
                sarvam_product="prism",
                model_name="sarvam-prism",
                latency_ms=25,
                usage_source="local_estimate",
                pricing_table_version="2026-12-v1",
                status="timeout",
                error_code="timeout",
            )

        if finding.deterministic_calc.rule_id == "line_item_arithmetic":
            triage = PrismTriageResult(
                is_recoverable_prob=0.96,
                recommended_action="verify_bill_math",
                action_confidence=0.93,
                urgency_score="important",
                routing_score=0.93,
                routing_formula_version="routing_v1",
                routing_bucket="draft_ready_for_user_approval",
            )
        elif finding.deterministic_calc.rule_id == "duplicate_line_item":
            triage = PrismTriageResult(
                is_recoverable_prob=0.80,
                recommended_action="verify_bill_math",
                action_confidence=0.72,
                urgency_score="review_soon",
                routing_score=0.72,
                routing_formula_version="routing_v1",
                routing_bucket="needs_user_confirmation",
            )
        else:
            triage = PrismTriageResult(
                is_recoverable_prob=0.35,
                recommended_action="keep_or_ignore",
                action_confidence=0.80,
                urgency_score="low_priority",
                routing_score=0.35,
                routing_formula_version="routing_v1",
                routing_bucket="low_priority_log",
            )

        return triage, AdapterUsageRecord(
            sarvam_product="prism",
            model_name="sarvam-prism",
            latency_ms=18,
            usage_source="provider_reported",
            input_units=200,
            output_units=0,
            estimated_cost_paise=0,
            pricing_table_version="2026-12-v1",
            status="ok",
        )


class FakeLLMGuide:
    """Deterministic fake LLMGuidanceProtocol tracking calls and supporting failure mode."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[str] = []

    async def generate_guidance(
        self, finding: AuditFinding, *, language: str = "en-IN"
    ) -> tuple[RecoveryGuidance | None, AdapterUsageRecord]:
        self.calls.append(finding.finding_id)
        if self.fail:
            return None, AdapterUsageRecord(
                sarvam_product="105b",
                model_name="sarvam-105b",
                latency_ms=50,
                usage_source="local_estimate",
                pricing_table_version="2026-12-v1",
                status="error",
                error_code="http_500",
            )
        return (
            RecoveryGuidance(
                ai_generated=True,
                summary_text=f"[{language}] Review {finding.title}.",
                user_action_steps=["Check printed bill.", "Discuss with store."],
                draft_message="Hi, please review this line discrepancy.",
                disclaimer="AI-generated explanation for user review only.",
            ),
            AdapterUsageRecord(
                sarvam_product="105b",
                model_name="sarvam-105b",
                latency_ms=40,
                usage_source="provider_reported",
                input_units=120,
                output_units=60,
                pricing_table_version="2026-12-v1",
                status="ok",
            ),
        )


def _setup_app(tmp_path, monkeypatch, *, prism, llm):
    db_file = tmp_path / "m3_triage.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    get_settings.cache_clear()
    app = create_app()
    app.state.prism_adapter = prism
    app.state.llm_adapter = llm
    app.state.rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)
    return app


def test_routing_buckets_gate_auto_draft_and_hitl_confirm_persists(tmp_path, monkeypatch):
    fake_llm = FakeLLMGuide()
    app = _setup_app(tmp_path, monkeypatch, prism=FakePrismRouter(), llm=fake_llm)

    with TestClient(app) as client:
        res = client.post("/api/audit/demo/kirana_bill_synthetic?include_ai=true&language=hi-IN")
        assert res.status_code == 200
        body = res.json()
        session = body["session"]
        findings = session["findings"]
        assert len(findings) == 3

        # Only >= 0.90 bucket (line_item_arithmetic) auto-generated 105B draft
        f_high = next(f for f in findings if f["deterministic_calc"]["rule_id"] == "line_item_arithmetic")
        f_mid = next(f for f in findings if f["deterministic_calc"]["rule_id"] == "duplicate_line_item")
        f_low = next(f for f in findings if f["deterministic_calc"]["rule_id"] == "invoice_grand_total")

        assert f_high["prism_triage"]["routing_bucket"] == "draft_ready_for_user_approval"
        assert f_high["guidance_draft"] is not None
        assert f_high["guidance_draft"]["ai_generated"] is True

        assert f_mid["prism_triage"]["routing_bucket"] == "needs_user_confirmation"
        assert f_mid["guidance_draft"] is None

        assert f_low["prism_triage"]["routing_bucket"] == "low_priority_log"
        assert f_low["guidance_draft"] is None
        assert fake_llm.calls == [f_high["finding_id"]]

        # HITL confirmation triggers 105B on f_mid and persists to SQLite
        sid = session["session_id"]
        confirm_res = client.post(
            f"/api/sessions/{sid}/findings/{f_mid['finding_id']}/confirm-draft",
            json={"language": "hi-IN"},
        )
        assert confirm_res.status_code == 200
        confirm_body = confirm_res.json()
        assert confirm_body["finding"]["guidance_draft"] is not None
        assert "[hi-IN]" in confirm_body["finding"]["guidance_draft"]["summary_text"]
        assert confirm_body["telemetry"]["status"] == "ok"

        reloaded = client.get(f"/api/sessions/{sid}").json()
        reloaded_mid = next(f for f in reloaded["findings"] if f["finding_id"] == f_mid["finding_id"])
        assert reloaded_mid["guidance_draft"] is not None


def test_prism_timeout_and_105b_failure_preserve_deterministic_findings(tmp_path, monkeypatch):
    app = _setup_app(
        tmp_path,
        monkeypatch,
        prism=FakePrismRouter(fail=True),
        llm=FakeLLMGuide(fail=True),
    )

    with TestClient(app) as client:
        res = client.post("/api/audit/demo/kirana_bill_synthetic?include_ai=true")
        assert res.status_code == 200
        body = res.json()
        assert body["session"]["summary_metrics"]["one_time_observed_total_paise"] == 26500
        assert len(body["session"]["findings"]) == 3
        assert all(f["prism_triage"] is None for f in body["session"]["findings"])
        assert all(f["guidance_draft"] is None for f in body["session"]["findings"])
        assert any(t["status"] == "timeout" for t in body["telemetry"])

        # Manual confirm still degrades cleanly if 105B fails
        sid = body["session"]["session_id"]
        fid = body["session"]["findings"][0]["finding_id"]
        confirm = client.post(f"/api/sessions/{sid}/findings/{fid}/confirm-draft")
        assert confirm.status_code == 200
        assert confirm.json()["finding"]["guidance_draft"] is None
        assert confirm.json()["telemetry"]["status"] == "error"
