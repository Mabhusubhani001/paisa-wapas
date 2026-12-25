"""Jan Aushadhi reference catalog seeding and SQLite query helpers."""

from dataclasses import dataclass
import json
from pathlib import Path

import aiosqlite

SEED_FILE_PATH = Path(__file__).resolve().parent.parent / "data" / "jan_aushadhi_seed.json"


@dataclass(frozen=True)
class JanAushadhiEntry:
    """Reference medicine entry in jan_aushadhi_catalog."""

    active_ingredient: str
    strength: str
    dosage_form: str
    formulation_type: str
    pack_size: int
    pack_mrp_paise: int
    unit_price_paise: int
    nppa_capped: bool
    source_url: str
    last_verified_at: str


def load_seed_entries() -> list[JanAushadhiEntry]:
    """Load curated Jan Aushadhi reference entries from JSON seed file."""
    raw = json.loads(SEED_FILE_PATH.read_text(encoding="utf-8"))
    return [
        JanAushadhiEntry(
            active_ingredient=row["active_ingredient"],
            strength=row["strength"],
            dosage_form=row["dosage_form"],
            formulation_type=row["formulation_type"],
            pack_size=int(row["pack_size"]),
            pack_mrp_paise=int(row["pack_mrp_paise"]),
            unit_price_paise=int(row["unit_price_paise"]),
            nppa_capped=bool(row["nppa_capped"]),
            source_url=row["source_url"],
            last_verified_at=row["last_verified_at"],
        )
        for row in raw
    ]


async def seed_jan_aushadhi_catalog(db_path: str) -> int:
    """Idempotently populate jan_aushadhi_catalog if currently empty."""
    entries = load_seed_entries()
    async with aiosqlite.connect(db_path) as db:
        async with db.execute("SELECT COUNT(*) FROM jan_aushadhi_catalog") as cursor:
            row = await cursor.fetchone()
            existing_count = row[0] if row else 0
        if existing_count > 0:
            return 0
        await db.executemany(
            """
            INSERT INTO jan_aushadhi_catalog (
                active_ingredient, strength, dosage_form, formulation_type,
                pack_size, pack_mrp_paise, unit_price_paise, nppa_capped,
                source_url, last_verified_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    e.active_ingredient,
                    e.strength,
                    e.dosage_form,
                    e.formulation_type,
                    e.pack_size,
                    e.pack_mrp_paise,
                    e.unit_price_paise,
                    1 if e.nppa_capped else 0,
                    e.source_url,
                    e.last_verified_at,
                )
                for e in entries
            ],
        )
        await db.commit()
        return len(entries)


async def load_jan_aushadhi_catalog(db_path: str) -> list[JanAushadhiEntry]:
    """Read all reference entries from SQLite jan_aushadhi_catalog."""
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            """
            SELECT active_ingredient, strength, dosage_form, formulation_type,
                   pack_size, pack_mrp_paise, unit_price_paise, nppa_capped,
                   source_url, last_verified_at
            FROM jan_aushadhi_catalog
            ORDER BY id ASC
            """
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        JanAushadhiEntry(
            active_ingredient=r[0],
            strength=r[1],
            dosage_form=r[2],
            formulation_type=r[3],
            pack_size=int(r[4]),
            pack_mrp_paise=int(r[5]),
            unit_price_paise=int(r[6]),
            nppa_capped=bool(r[7]),
            source_url=r[8],
            last_verified_at=r[9],
        )
        for r in rows
    ]
