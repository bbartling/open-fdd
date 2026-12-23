"""DataFusion dialect shims (#1835 slice C)."""
from __future__ import annotations

import dataclasses
import json
import math
import re
from pathlib import Path

import pytest

from open_fdd.parity.datafusion_dialect import mod_float64_arrays, rewrite_rule_sql_for_datafusion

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


def test_rewrite_infinity_bounds_to_is_finite_f64_udf() -> None:
    sql = (
        "CAST(electric_energy AS DOUBLE PRECISION) > '-Infinity'\n"
        "    AND CAST(electric_energy AS DOUBLE PRECISION) < 'Infinity'"
    )
    out = rewrite_rule_sql_for_datafusion(sql)
    assert "is_finite_f64(CAST(electric_energy AS DOUBLE PRECISION))" in out
    assert "'-Infinity'" not in out


def test_rewrite_postgres_to_char_yyyy_mm_to_datafusion_strftime() -> None:
    pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    raw = pack["rules"]["UTIL-MONTHLY"]["sql"]
    assert "to_char(" in raw and "'YYYY-MM'" in raw
    out = rewrite_rule_sql_for_datafusion(raw)
    assert "'YYYY-MM'" not in out
    assert "to_char(" in out and "'%Y-%m'" in out
    assert rewrite_rule_sql_for_datafusion(out) == out


def test_mod_float64_arrays_fmod_semantics() -> None:
    pa = pytest.importorskip("pyarrow")
    cases = [
        (5.0, 2.0, math.fmod(5.0, 2.0)),
        (-5.0, 2.0, math.fmod(-5.0, 2.0)),
        (5.0, -2.0, math.fmod(5.0, -2.0)),
        (-5.0, -2.0, math.fmod(-5.0, -2.0)),
        (0.0, 2.0, 0.0),
    ]
    for a, b, want in cases:
        out = mod_float64_arrays(pa.array([a]), pa.array([b]))
        assert out[0].as_py() == pytest.approx(want)

    zero_div = mod_float64_arrays(pa.array([1.0]), pa.array([0.0]))
    assert zero_div[0].as_py() is None

    null_left = mod_float64_arrays(pa.array([None], type=pa.float64()), pa.array([2.0]))
    assert null_left[0].as_py() is None


def test_mod_udf_evaluated_in_datafusion_sql() -> None:
    pytest.importorskip("datafusion")
    pa = pytest.importorskip("pyarrow")
    from datafusion import SessionContext

    from open_fdd.parity.datafusion_dialect import prepare_datafusion_session

    ctx = SessionContext()
    prepare_datafusion_session(ctx)
    tbl = ctx.from_pydict(
        {
            "a": [5.0, -5.0, 5.0, 1.0, None],
            "b": [2.0, 2.0, -2.0, 0.0, 2.0],
        }
    )
    ctx.register_table("mod_cases", tbl)
    batch = ctx.sql("SELECT a, b, mod(a, b) AS r FROM mod_cases ORDER BY a NULLS LAST, b").collect()[0]
    tab = batch.to_pydict()
    got = {(tab["a"][i], tab["b"][i]): tab["r"][i] for i in range(len(tab["a"]))}
    assert got[(5.0, 2.0)] == pytest.approx(math.fmod(5.0, 2.0))
    assert got[(-5.0, 2.0)] == pytest.approx(math.fmod(-5.0, 2.0))
    assert got[(5.0, -2.0)] == pytest.approx(math.fmod(5.0, -2.0))
    assert got[(1.0, 0.0)] is None
    assert got[(None, 2.0)] is None


def _load_generated_dataset_into_datafusion(ctx, pack: dict, ds) -> None:
    duck_type = {"double": "DOUBLE", "text": "VARCHAR", "timestamp": "TIMESTAMP"}
    tables = {t: [dict(c) for c in cols] for t, cols in pack["contract"].items()}
    have = {c["name"] for c in tables["history"]}
    for col in ds.history_columns:
        if col["name"] not in have:
            tables["history"].append(
                {"name": col["name"], "type": "text" if col["type"] == "text" else "double"}
            )
    input_map = {
        "history": ds.history,
        "weather": ds.weather,
        "sensor_history": ds.sensor_history,
        "sweep_series": getattr(ds, "sweep_series", []),
        "utility_interval": ds.utility_interval,
        "utility_monthly": ds.utility_monthly,
    }
    from datetime import datetime, timezone

    def cell(row: dict, col: dict):
        key = "ts" if col["name"] == "timestamp_utc" else col["name"]
        raw = row.get(key)
        if raw is None:
            return None
        if col["type"] == "timestamp":
            return datetime.fromtimestamp(float(raw) / 1000.0, tz=timezone.utc)
        if col["type"] == "text":
            return str(raw)
        val = float(raw)
        return None if math.isnan(val) else val

    for table, spec in tables.items():
        rows = input_map.get(table) or []
        if rows:
            columns = {c["name"]: [cell(r, c) for r in rows] for c in spec}
            ctx.register_table(table, ctx.from_pydict(columns))
        else:
            ddl = ", ".join(f'{c["name"]} {duck_type[c["type"]]}' for c in spec)
            ctx.sql(f"CREATE TABLE {table} ({ddl})")


def test_pid_hunt_1_executes_with_mod_on_generated_history() -> None:
    """Empty-schema plans do not call ``mod``; populated history must execute the UDF."""
    pytest.importorskip("datafusion")
    pytest.importorskip("pandas")
    from datafusion import SessionContext

    from open_fdd.parity.dataset import generate
    from open_fdd.parity.datafusion_dialect import (
        prepare_datafusion_session,
        rewrite_rule_sql_for_datafusion,
    )

    pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    ds = generate(seed=0, equips=1, days=1, profile="basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: 4 * 3600 // ds.step_seconds]
    for k, row in enumerate(rows):
        row.update(
            operating_status=1.0,
            supply_fan_operating_status=1.0,
            supply_fan_command=1.0,
            operating_mode_status=1.0,
            outdoor_air_intake_damper_position_command=None,
            cooling_valve_position_command=20.0 if k % 2 == 0 else 80.0,
            heating_valve_position_command=None,
            damper_position=None,
        )
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])

    ctx = SessionContext()
    prepare_datafusion_session(ctx)
    _load_generated_dataset_into_datafusion(ctx, pack, ds)
    sql = rewrite_rule_sql_for_datafusion(pack["rules"]["PID-HUNT-1"]["sql"])
    batch = ctx.sql(sql).collect()[0]
    fault_col = batch.column(batch.schema.get_field_index("fault_hours"))
    fault_hours = fault_col[0].as_py()
    assert fault_hours is None or float(fault_hours) >= 0.0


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
