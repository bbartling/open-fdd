"""DataFusion dialect shims (#1835 slice C)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from open_fdd.parity.datafusion_dialect import rewrite_rule_sql_for_datafusion

ROOT = Path(__file__).resolve().parents[2]
PACK_PATH = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"

SLICE_C_RULES = ("PID-HUNT-1", "SHORT-CYCLE", "VAV-4", "VAV-6")

_RP_PATTERN = re.compile(
    r"\(SELECT rpx\.no_run_proof FROM rp rpx WHERE rpx\.equipment_id",
    re.IGNORECASE,
)
_RP_MAX_PATTERN = re.compile(
    r"\(SELECT MAX\(rpx\.no_run_proof\) FROM rp rpx WHERE rpx\.equipment_id",
    re.IGNORECASE,
)


@pytest.fixture(scope="module")
def pack_rules() -> dict[str, str]:
    pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    return {rid: pack["rules"][rid]["sql"] for rid in SLICE_C_RULES}


def test_rewrite_adds_max_on_run_proof_scalar_subquery(pack_rules: dict[str, str]) -> None:
    for rid in ("PID-HUNT-1", "VAV-4", "VAV-6"):
        raw = pack_rules[rid]
        assert _RP_PATTERN.search(raw)
        out = rewrite_rule_sql_for_datafusion(raw)
        assert not _RP_PATTERN.search(out)
        assert _RP_MAX_PATTERN.search(out)


def test_rewrite_inverts_short_cycle_held_s(pack_rules: dict[str, str]) -> None:
    raw = pack_rules["SHORT-CYCLE"]
    assert "THEN dt_fwd ELSE 0.0 END AS held_s" in raw
    out = rewrite_rule_sql_for_datafusion(raw)
    assert "THEN dt_fwd ELSE 0.0 END AS held_s" not in out
    assert "OR dt_fwd >" in out and "ELSE dt_fwd END AS held_s" in out


def test_rewrite_is_idempotent(pack_rules: dict[str, str]) -> None:
    for rid in SLICE_C_RULES:
        once = rewrite_rule_sql_for_datafusion(pack_rules[rid])
        twice = rewrite_rule_sql_for_datafusion(once)
        assert once == twice


@pytest.mark.parametrize("rule_id", SLICE_C_RULES)
def test_slice_c_rules_execute_on_empty_schema(rule_id: str, pack_rules: dict[str, str]) -> None:
    pytest.importorskip("datafusion")
    pytest.importorskip("pyarrow")
    from datafusion import SessionContext

    from open_fdd.parity.dataset import generate
    from open_fdd.parity.datafusion_dialect import (
        prepare_datafusion_session,
        rewrite_rule_sql_for_datafusion,
    )

    pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    ds = generate(seed=0, equips=2, days=1, profile="basic")
    duck_type = {"double": "DOUBLE", "text": "VARCHAR", "timestamp": "TIMESTAMP"}

    ctx = SessionContext()
    prepare_datafusion_session(ctx)
    tables = {t: [dict(c) for c in cols] for t, cols in pack["contract"].items()}
    have = {c["name"] for c in tables["history"]}
    for col in ds.history_columns:
        if col["name"] not in have:
            tables["history"].append(
                {"name": col["name"], "type": "text" if col["type"] == "text" else "double"}
            )
    for table, spec in tables.items():
        ddl = ", ".join(f'{c["name"]} {duck_type[c["type"]]}' for c in spec)
        ctx.sql(f"CREATE TABLE {table} ({ddl})")

    sql = rewrite_rule_sql_for_datafusion(pack_rules[rule_id])
    ctx.sql(sql).collect()
