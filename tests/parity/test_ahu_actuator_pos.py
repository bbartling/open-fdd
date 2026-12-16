"""#2002: AHU actuator command vs feedback rules — SQL == pandas on directed and inject windows."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")

from adapters import DuckDBAdapter, PostgresAdapter, postgres_configured  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

RULES = ("AHU-OA-DMP-POS", "AHU-CLG-VLV-POS", "AHU-HTG-VLV-POS")
FAN = {"supply_fan_operating_status": 1.0, "supply_fan_command": 1.0, "operating_status": 1.0}

MISMATCH = {
    "AHU-OA-DMP-POS": {
        "outdoor_air_intake_damper_position_command": 80.0,
        "outdoor_air_intake_damper_position": 20.0,
    },
    "AHU-CLG-VLV-POS": {
        "cooling_valve_position_command": 80.0,
        "cooling_valve_position": 20.0,
    },
    "AHU-HTG-VLV-POS": {
        "heating_valve_position_command": 80.0,
        "heating_valve_position": 20.0,
    },
}
ROLES = {
    "AHU-OA-DMP-POS": (
        "outdoor_air_intake_damper_position_command",
        "outdoor_air_intake_damper_position",
    ),
    "AHU-CLG-VLV-POS": ("cooling_valve_position_command", "cooling_valve_position"),
    "AHU-HTG-VLV-POS": ("heating_valve_position_command", "heating_valve_position"),
}


def _hours(ds, rule: str, *, engine="duckdb"):
    ad = PostgresAdapter() if engine == "postgres" else DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats.get("errors", {}) == {}, ad.stats.get("errors")
    sql = float(out[rule][0]["fault_hours"] or 0.0)
    eq = ds.equipment[0]["equipment_id"]
    pandas_h = float(reference(ds, [rule])[rule][eq]["pandas"] or 0.0)
    return sql, pandas_h


def _frame(rule: str, *, cmd: float, pos: float, fan_on: bool = True):
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    n = 4 * 3600 // ds.step_seconds
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][:n]
    cmd_col, pos_col = ROLES[rule]
    extra = {cmd_col: cmd, pos_col: pos}
    if fan_on:
        extra.update(FAN)
    else:
        extra.update({"supply_fan_operating_status": 0.0, "supply_fan_command": 0.0, "operating_status": 0.0})
    for r in rows:
        r.update(extra)
    out = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    return out, eq


@pytest.mark.parametrize("rule", RULES)
def test_inject_window_fires_sql_eq_pandas(rule):
    ds = generate(0, 4, 2, "inject")
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_out = ad.run([rule])
    finally:
        ad.close()
    sql_h = sum(float(r.get("fault_hours") or 0.0) for r in sql_out[rule])
    assert sql_h > 0.0


@pytest.mark.parametrize("rule", RULES)
def test_large_mismatch_while_fan_on(rule):
    ds, _ = _frame(rule, cmd=80.0, pos=20.0, fan_on=True)
    sql, pandas_h = _hours(ds, rule)
    assert sql > 0.0 and pandas_h > 0.0
    assert sql == pytest.approx(pandas_h, abs=0.02)


@pytest.mark.parametrize("rule", RULES)
def test_small_mismatch_is_not_a_fault(rule):
    ds, _ = _frame(rule, cmd=50.0, pos=40.0, fan_on=True)
    sql, pandas_h = _hours(ds, rule)
    assert sql == 0.0 and pandas_h == 0.0


@pytest.mark.parametrize("rule", RULES)
def test_fan_off_is_not_assessed(rule):
    ds, _ = _frame(rule, cmd=80.0, pos=20.0, fan_on=False)
    sql, pandas_h = _hours(ds, rule)
    assert sql == 0.0 and pandas_h == 0.0


@pytest.mark.parametrize("rule", RULES)
def test_required_role_skip_when_feedback_missing(rule):
    ds, _ = _frame(rule, cmd=80.0, pos=20.0)
    pos_col = ROLES[rule][1]
    eq = ds.equipment[0]["equipment_id"]
    rows = []
    for r in ds.history:
        row = dict(r)
        if row["equipment_id"] == eq:
            row[pos_col] = None
        rows.append(row)
    ds = dataclasses.replace(ds, history=rows)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run([rule])
    finally:
        ad.close()
    assert out[rule][0]["fault_hours"] is None
    assert float(out[rule][0]["covered_hours"] or 0.0) == 0.0


@pytest.mark.skipif(not postgres_configured(), reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
@pytest.mark.parametrize("rule", RULES)
def test_postgres_matches_duckdb(rule):
    ds, _ = _frame(rule, cmd=80.0, pos=20.0)
    duck, _ = _hours(ds, rule, engine="duckdb")
    pg, _ = _hours(ds, rule, engine="postgres")
    assert pg == pytest.approx(duck, abs=1e-9)
