"""#1913: PID-HUNT-1 scores each bound control output on its own and ORs them, in SQL as in pandas.

The SQL used to take, per sample, the first present of OA damper, cooling valve, heating valve or damper position and score that one
blended series; with two outputs bound, a steady OA damper hid a hunting cooling valve.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
RULE = "PID-HUNT-1"


def _dataset(per_sample):
    """One equipment for HOURS hours, fan and run proof on; ``per_sample(k)`` gives the control-output columns of sample k."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for k, r in enumerate(rows):
        r.update(operating_status=1.0, supply_fan_operating_status=1.0, supply_fan_command=1.0, operating_mode_status=1.0)
        r.update(outdoor_air_intake_damper_position_command=None, cooling_valve_position_command=None,
                 heating_valve_position_command=None, damper_position=None)
        r.update(per_sample(k))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(per_sample):
    ds = _dataset(per_sample)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run([RULE])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows[RULE][0]["fault_hours"] or 0.0)
    pandas = reference(ds, [RULE], params={"require_run_proof": 0})[RULE][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def _hunt(k):
    return 20.0 if k % 2 == 0 else 80.0


def test_steady_damper_does_not_hide_a_hunting_valve():
    sql, pandas = _hours(lambda k: {"outdoor_air_intake_damper_position_command": 50.0, "cooling_valve_position_command": _hunt(k)})
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_hunting_heating_valve_behind_a_steady_cooling_valve_and_damper():
    sql, pandas = _hours(lambda k: {"outdoor_air_intake_damper_position_command": 50.0, "cooling_valve_position_command": 30.0,
                                    "heating_valve_position_command": _hunt(k)})
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_two_hunting_outputs():
    sql, pandas = _hours(lambda k: {"outdoor_air_intake_damper_position_command": _hunt(k), "cooling_valve_position_command": _hunt(k + 1)})
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_all_steady_is_clear():
    sql, pandas = _hours(lambda k: {"outdoor_air_intake_damper_position_command": 50.0, "cooling_valve_position_command": 30.0})
    assert sql == 0.0 and pandas == 0.0
