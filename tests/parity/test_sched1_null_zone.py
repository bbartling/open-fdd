"""#1951 / #1924: SCHED-1 with NULL or partial zone temperature is not assessed (unknown), SQL == pandas."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4                      # well past the 30 min confirm time
IN_BAND, OUT_OF_BAND = 22.0, 30.0   # degC


def _dataset(zone):
    """One AHU for HOURS hours: unoccupied, fan running, zone temperature from ``zone(i)`` (None = NULL)."""
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(occupancy_status=0.0, supply_fan_operating_status=1, supply_fan_command=1,
                 zone_air_temperature=zone(i))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(zone):
    ds = _dataset(zone)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["SCHED-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["SCHED-1"][0]["fault_hours"] or 0.0)
    pandas = reference(ds, ["SCHED-1"], params={"require_run_proof": 0})["SCHED-1"][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def test_whole_series_null_zone_is_not_assessed_in_both():
    sql, pandas = _hours(lambda i: None)
    assert sql == 0.0 and pandas == 0.0


def test_some_null_zone_samples_are_not_assessed_in_both():
    """NULL samples are not in-band; only contiguous known in-band unoccupied fan time can fault."""
    sql_cont, pandas_cont = _hours(lambda i: IN_BAND)
    sql, pandas = _hours(lambda i: None if i % 3 == 0 else IN_BAND)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert sql < sql_cont and pandas < pandas_cont


def test_continuous_in_band_unoccupied_fan_still_faults_in_both():
    sql, pandas = _hours(lambda i: IN_BAND)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_out_of_band_zone_is_clear_in_both():
    sql, pandas = _hours(lambda i: OUT_OF_BAND)
    assert sql == 0.0 and pandas == 0.0