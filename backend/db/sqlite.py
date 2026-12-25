"""Lean 3-table SQLite persistence layer with automatic TTL cleanup."""

from datetime import datetime, timezone
from pathlib import Path
import aiosqlite

REQUIRED_TABLES = (
    "jan_aushadhi_catalog",
    "audit_sessions",
    "telemetry_logs",
)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS jan_aushadhi_catalog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    active_ingredient TEXT NOT NULL,
    strength TEXT NOT NULL,
    dosage_form TEXT NOT NULL,
    formulation_type TEXT NOT NULL,
    pack_size INTEGER NOT NULL,
    pack_mrp_paise INTEGER NOT NULL,
    unit_price_paise INTEGER NOT NULL,
    nppa_capped INTEGER NOT NULL DEFAULT 0 CHECK (nppa_capped IN (0, 1)),
    source_url TEXT NOT NULL,
    last_verified_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_sessions (
    session_id TEXT PRIMARY KEY,
    doc_type TEXT NOT NULL,
    rule_bundle_version TEXT NOT NULL,
    extraction_status TEXT NOT NULL,
    summary_metrics_json TEXT NOT NULL,
    findings_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_sessions_expires_at
    ON audit_sessions (expires_at);

CREATE TABLE IF NOT EXISTS telemetry_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NULL,
    sarvam_product TEXT NOT NULL,
    model_name TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    usage_source TEXT NOT NULL,
    input_units INTEGER NULL,
    output_units INTEGER NULL,
    estimated_cost_paise INTEGER NULL,
    status TEXT NOT NULL,
    error_code TEXT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES audit_sessions (session_id) ON DELETE SET NULL
);
"""


def _ensure_parent_dir(db_path: str) -> None:
    if db_path != ":memory:" and not db_path.startswith("file:"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)


async def init_db(db_path: str) -> None:
    """Create the 3 baseline SQLite tables if they do not exist."""
    _ensure_parent_dir(db_path)
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(SCHEMA_SQL)
        await db.commit()


async def purge_expired_sessions(db_path: str, now: datetime | None = None) -> int:
    """Delete audit_sessions whose expires_at is earlier than now (UTC ISO-8601)."""
    if not Path(db_path).exists():
        return 0
    current = (now or datetime.now(timezone.utc)).isoformat()
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON;")
        cursor = await db.execute(
            "DELETE FROM audit_sessions WHERE expires_at < ?",
            (current,),
        )
        await db.commit()
        return cursor.rowcount


async def check_db_ready(db_path: str) -> tuple[bool, list[str]]:
    """Verify SQLite connectivity and presence of all 3 required tables."""
    if db_path != ":memory:" and not Path(db_path).exists():
        return False, list(REQUIRED_TABLES)
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ) as cursor:
            rows = await cursor.fetchall()
    existing = {row[0] for row in rows}
    missing = [table for table in REQUIRED_TABLES if table not in existing]
    return len(missing) == 0, missing
