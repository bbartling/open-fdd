"""#1972: build_sql_pack fails loudly instead of falling back to stale output_columns."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/nf"))

import build_sql_pack as bsp  # noqa: E402

RULE = "VAV-1"


def test_shipped_rules_build_clean():
    assert RULE in bsp.build()["pack-postgres.json"]["rules"]


def test_untranslatable_sql_fails_with_rule_id(monkeypatch):
    real = bsp.render

    def bad(rid, poll):
        sql = real(rid, poll)
        return sql.replace("SELECT", "SELECT CAST(1 AS BIGINT) AS bad_col,", 1) if rid == RULE else sql

    monkeypatch.setattr(bsp, "render", bad)
    monkeypatch.setattr(bsp, "rule_tuning_templates", lambda *a, **k: {})  # runs after the check; not under test
    with pytest.raises(bsp.BuildError) as exc:
        bsp.build()
    msg = str(exc.value)
    assert f"{RULE}: SQLite translation/prepare check failed: CAST to bigint" in msg


def test_registry_output_columns_mismatch_fails(monkeypatch):
    reg = bsp.load_registry()
    reg[RULE] = {**reg[RULE], "output_columns": ["equipment_id", "fault_hours"]}
    monkeypatch.setattr(bsp, "load_registry", lambda: reg)
    with pytest.raises(bsp.BuildError) as exc:
        bsp.build()
    assert f"{RULE}: registry.yaml output_columns" in str(exc.value)
