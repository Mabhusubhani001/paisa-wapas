"""Integration tests for /health, /health/ready, SQLite TTL cleanup, and error hygiene."""

from datetime import datetime, timedelta, timezone
import aiosqlite
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.db.sqlite import REQUIRED_TABLES, purge_expired_sessions
from backend.main import create_app


def test_health_and_readiness(tmp_path, monkeypatch):
    db_file = tmp_path / "test_paisa_wapas.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("SARVAM_API_KEY", "dummy-secret-never-leaked")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as client:
        live_res = client.get("/health")
        assert live_res.status_code == 200
        assert live_res.json() == {"status": "ok"}

        ready_res = client.get("/health/ready")
        assert ready_res.status_code == 200
        body = ready_res.json()
        assert body["status"] == "ready"
        assert body["database_ready"] is True
        assert body["missing_tables"] == []
        assert body["sarvam_api_key_configured"] is True
        assert "dummy-secret-never-leaked" not in ready_res.text


async def test_sqlite_tables_and_expired_session_purge(tmp_path, monkeypatch):
    db_file = tmp_path / "ttl_test.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("SARVAM_API_KEY", "")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app) as client:
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["sarvam_api_key_configured"] is False

    now = datetime.now(timezone.utc)
    expired_at = (now - timedelta(hours=1)).isoformat()
    active_at = (now + timedelta(hours=23)).isoformat()
    created_at = now.isoformat()

    async with aiosqlite.connect(str(db_file)) as db:
        async with db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ) as cursor:
            tables = {row[0] for row in await cursor.fetchall()}
        for required in REQUIRED_TABLES:
            assert required in tables

        await db.execute(
            """
            INSERT INTO audit_sessions (
                session_id, doc_type, rule_bundle_version, extraction_status,
                summary_metrics_json, findings_json, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("expired-1", "bank_statement", "v1.0.0", "validated", "{}", "[]", created_at, expired_at),
        )
        await db.execute(
            """
            INSERT INTO audit_sessions (
                session_id, doc_type, rule_bundle_version, extraction_status,
                summary_metrics_json, findings_json, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("active-1", "bank_statement", "v1.0.0", "validated", "{}", "[]", created_at, active_at),
        )
        await db.commit()

    purged = await purge_expired_sessions(str(db_file), now=now)
    assert purged == 1

    async with aiosqlite.connect(str(db_file)) as db:
        async with db.execute("SELECT session_id FROM audit_sessions") as cursor:
            remaining = [row[0] for row in await cursor.fetchall()]
        assert remaining == ["active-1"]


def test_structured_error_hides_stack_traces(tmp_path, monkeypatch):
    db_file = tmp_path / "err_test.db"
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    get_settings.cache_clear()

    app = create_app()

    @app.get("/_test_boom")
    async def boom():
        raise RuntimeError("sensitive internal detail C:\\secret\\path")

    @app.get("/_test_http_err")
    async def http_err():
        raise HTTPException(
            status_code=400,
            detail={"error_code": "bad_input", "message": "Invalid input."},
        )

    with TestClient(app, raise_server_exceptions=False) as client:
        err_res = client.get("/_test_boom")
        assert err_res.status_code == 500
        err_json = err_res.json()
        assert err_json["error_code"] == "internal_error"
        assert err_json["message"] == "An unexpected error occurred."
        assert "request_id" in err_json
        assert "secret" not in err_res.text
        assert "Traceback" not in err_res.text

        http_res = client.get("/_test_http_err")
        assert http_res.status_code == 400
        assert http_res.json()["error_code"] == "bad_input"
