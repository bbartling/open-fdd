"""DataFusion parity: decorrelate nested weather NOT EXISTS on the sixteen skip rules."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

df = pytest.importorskip("datafusion")
pytest.importorskip("pandas")

from open_fdd.parity.datafusion_sql import (  # noqa: E402
    EXISTS_DECORRELATION_RULE_IDS,
    decorrelate_nested_weather_exists,
    prepare_rule_sql_for_datafusion,
)

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"


@pytest.mark.parametrize("rule_id", EXISTS_DECORRELATION_RULE_IDS)
def test_pack_contains_nested_weather_exists(rule_id: str) -> None:
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    sql = pack["rules"][rule_id]["sql"]
    out = decorrelate_nested_weather_exists(sql)
    assert "weather_asof_equipment AS (" in out
    assert "NOT EXISTS (SELECT 1 FROM weather w" not in out
    assert prepare_rule_sql_for_datafusion(sql) == out


def _df_type(sql_type: str) -> str:
    if sql_type == "timestamp":
        return "TIMESTAMP"
    if sql_type == "text":
        return "VARCHAR"
    return "DOUBLE"


def _empty_table_ddl(pack: dict) -> list[str]:
    stmts = ["CREATE SCHEMA IF NOT EXISTS fdd"]
    for table, cols in pack["contract"].items():
        parts = [f"{c['name']} {_df_type(c['type'])}" for c in cols]
        stmts.append(f"CREATE TABLE {table} ({', '.join(parts)})")
    return stmts


@pytest.mark.parametrize("rule_id", EXISTS_DECORRELATION_RULE_IDS)
def test_decorrelated_sql_executes_on_empty_schema(rule_id: str) -> None:
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    sql = prepare_rule_sql_for_datafusion(pack["rules"][rule_id]["sql"])
    ctx = df.SessionContext()
    for stmt in _empty_table_ddl(pack):
        ctx.sql(stmt)
    # Should plan and return zero rows, not raise on Exists(...).
    batches = ctx.sql(sql).collect()
    assert batches is not None


def test_nested_exists_fails_without_rewrite() -> None:
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    raw = pack["rules"]["WX-1"]["sql"]
    ctx = df.SessionContext()
    for stmt in _empty_table_ddl(pack):
        ctx.sql(stmt)
    with pytest.raises(Exception, match="Exists"):
        ctx.sql(raw).collect()


def test_rewrite_preserves_semantics_in_duckdb() -> None:
    pytest.importorskip("duckdb")
    from adapters import DuckDBAdapter  # noqa: E402
    from open_fdd.parity import generate  # noqa: E402

    ds = generate(7, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    for r in ds.history:
        if r["equipment_id"] == eid:
            r.update(
                operating_status=1.0,
                supply_fan_command=1.0,
                outdoor_air_intake_damper_position_command=30.0,
            )
            r["outdoor_air_intake_temperature"] = None
            r["weather_service_air_temperature"] = None
    ds.weather = [
        {
            "ts": ds.history[0]["ts"] - 60_000,
            "weather_service_air_temperature": 5.0,
            "outdoor_air_intake_temperature": None,
            "weather_service_air_dew_point_temperature": None,
        }
    ]

    duck = DuckDBAdapter()
    duck.load(ds)
    pack = duck._pack
    raw = pack["rules"]["WX-1"]["sql"]
    rewritten = prepare_rule_sql_for_datafusion(raw)
    raw_df = duck._conn.execute(raw).fetchdf()
    new_df = duck._conn.execute(rewritten).fetchdf()
    duck.close()
    assert list(raw_df.columns) == list(new_df.columns)
    assert raw_df.sort_values("equipment_id").reset_index(drop=True).equals(
        new_df.sort_values("equipment_id").reset_index(drop=True)
    )
