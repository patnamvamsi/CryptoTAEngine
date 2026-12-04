from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from core.config import settings

pytestmark = pytest.mark.integration
SQL = Path(__file__).resolve().parents[2] / "app" / "validation" / "migrations" / "001_validation.sql"


def test_at_06_12_migration_is_idempotent():
    engine = create_engine(settings.DATABASE_URL)
    lines = [l for l in SQL.read_text().splitlines() if not l.startswith("--")]
    statements = [s for s in "\n".join(lines).split(";") if s.strip()]
    for _ in range(2):
        with engine.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))
    tables = set(inspect(engine).get_table_names())
    assert {"validation_profiles", "validation_runs", "validation_audit", "trial_ledger",
            "trial_series_cache"} <= tables
