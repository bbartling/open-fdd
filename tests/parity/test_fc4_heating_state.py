"""#1907: FC4 counts heating as an operating state in SQL, as pandas does (the SQL folded heating into minimum OA)."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4  # well past the 1 h confirm time


def _dataset(heating):
    """One AHU, fan on, run proof on, damper shut, cooling off; heating valve (percent) follows ``heating(i)``."""
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(operating_status=1.0, operating_mode_status=1.0, supply_fan_command=100.0, supply_fan_operating_status=1.0,
                 outdoor_air_intake_damper_position_command=0.0, cooling_valve_position_command=0.0,
                 heating_valve_position_command=heating(i))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(heating):
    ds = _dataset(heating)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["FC4"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["FC4"][0]["fault_hours"] or 0.0)
    pandas = reference(ds, ["FC4"], params={"require_run_proof": 0})["FC4"][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def test_heating_toggling_against_minimum_oa_hunts_in_sql_and_pandas():
    sql, pandas = _hours(lambda i: 50.0 if i % 2 else 0.0)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_steady_heating_does_not_hunt_in_sql_or_pandas():
    sql, pandas = _hours(lambda i: 50.0)
    assert sql == 0.0 and pandas == 0.0
