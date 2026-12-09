"""#1922: the control-loop gate reads operating_mode_status in SQL as in pandas (FC4, PID-HUNT-1, VAV-4).

pandas gates these three rules on the fan running AND the operating mode being on (``operational_gate`` kind ``control_loop``);
the SQL of FC4 and VAV-4 had no mode term, so with the mode role bound and 0 the engines scored different samples.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 6  # well past every confirm time

# rule -> per-sample control columns that hold the fault condition for the whole run
FAULT = {
    "FC4": lambda k: {"outdoor_air_intake_damper_position_command": 0.0, "cooling_valve_position_command": 0.0,
                      "heating_valve_position_command": 50.0 if k % 2 else 0.0},
    "PID-HUNT-1": lambda k: {"cooling_valve_position_command": 20.0 if k % 2 == 0 else 80.0},
    "VAV-4": lambda k: {"damper_position": 100.0, "discharge_air_volume_flow_rate": 120.0},
}


def _hours(rule, mode):
    """Fault hours (SQL, pandas) of one equipment; ``mode(k)`` is operating_mode_status of sample k (None = not bound)."""
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: HOURS * 3600 // ds.step_seconds]
    for k, r in enumerate(rows):
        r.update(operating_status=1.0, supply_fan_operating_status=1.0, supply_fan_command=100.0, operating_mode_status=mode(k),
                 outdoor_air_intake_damper_position_command=None, cooling_valve_position_command=None,
                 heating_valve_position_command=None, damper_position=None, discharge_air_volume_flow_rate=None)
        r.update(FAULT[rule](k))
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(out[rule][0]["fault_hours"] or 0.0)
    pandas = reference(ds, [rule], params={"require_run_proof": 0})[rule][eq]["pandas"]
    return sql, float(pandas or 0.0)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_on_faults_in_sql_and_pandas(rule):
    sql, pandas = _hours(rule, lambda k: 1.0)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_off_is_clear_in_sql_and_pandas(rule):
    sql, pandas = _hours(rule, lambda k: 0.0)
    assert pandas == 0.0 and sql == 0.0


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_on_for_the_first_half_only(rule):
    half = HOURS * 3600 // 2 // 300  # basic samples every 5 min
    sql, pandas = _hours(rule, lambda k: 1.0 if k < half else 0.0)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.2)


@pytest.mark.parametrize("rule", sorted(FAULT))
def test_mode_not_bound_is_ungated(rule):
    sql, pandas = _hours(rule, lambda k: None)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)
