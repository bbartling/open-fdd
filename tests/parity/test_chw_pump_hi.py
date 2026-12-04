"""#1906: CHW-2 and CHW-4 gate on the tunable pump_hi (default 0.87, fraction 0-1), as pandas does; the SQL had a hard 0.5."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CAT = {r["rule_id"]: r["parameters"] for r in json.loads((ROOT / "sql" / "fdd" / "tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
PUMP_HI = CAT["CHW-2"]["pump_hi"]["default"]           # fraction 0-1
FLOW_HI = CAT["CHW-4"]["flow_hi"]["default"]           # L/s
DP_MARGIN = CAT["CHW-2"]["dp_margin"]["default"]       # Pa
DP_SP = 75842.327                                                 # Pa
HOURS = 4                                                         # well past the 5 min confirm time


def _dataset(rule, pump):
    """One equipment for HOURS hours: run proof on, the fault condition held, the pump command fixed at ``pump`` (fraction)."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(operating_status=1.0, chilled_water_pump_command=pump, pump_operating_status=1.0)
        if rule == "CHW-2":
            r.update(chilled_water_pressure_delta_setpoint=DP_SP, chilled_water_pressure_delta=DP_SP - DP_MARGIN - 5000.0)
        else:
            r.update(chilled_water_volume_flow_rate=FLOW_HI + 10.0)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(rule, pump):
    ds = _dataset(rule, pump)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows[rule][0]["fault_hours"] or 0.0)
    pandas = reference(ds, [rule], params={"require_run_proof": 0})[rule][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def test_default_is_the_shared_pandas_default():
    assert PUMP_HI == 0.87


@pytest.mark.parametrize("rule", ["CHW-2", "CHW-4"])
def test_pump_below_pump_hi_is_clear_in_sql_and_pandas(rule):
    sql, pandas = _hours(rule, 0.7)   # faulted in SQL only while the literal was 0.5
    assert sql == 0.0 and pandas == 0.0


@pytest.mark.parametrize("rule", ["CHW-2", "CHW-4"])
def test_pump_above_pump_hi_faults_in_sql_and_pandas(rule):
    sql, pandas = _hours(rule, 0.9)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)
