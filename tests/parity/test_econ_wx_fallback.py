"""#1923: ECON-3, ECON-6 and ECON-7 fall back to the site weather per sample when the equipment web-weather column is gappy.

SQL takes the equipment column, else the site weather as-of value, for each sample. pandas used the equipment column alone
as soon as it had one reading, so the samples where it was empty never saw the site weather.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 6   # well past every confirm time; the first half has a warm/mild web column, the second half has none
# rule -> (site weather dry bulb C, equipment web column in the first half C, row overrides)
CASES = {
    "ECON-3": (18.0, 30.0, {"outdoor_air_intake_damper_position_command": 10, "cooling_valve_position_command": 50}),
    "ECON-6": (-10.0, 5.0, {"outdoor_air_intake_damper_position_command": 60}),
    "ECON-7": (18.0, 30.0, {"outdoor_air_intake_damper_position_command": 10, "cooling_valve_position_command": 50}),
}


def _dataset(rule):
    db, first_half, over = CASES[rule]
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][: HOURS * 3600 // ds.step_seconds]
    half = len(rows) // 2
    for i, r in enumerate(rows):
        r.update(operating_status=1.0, supply_fan_command=1.0, supply_fan_operating_status=1.0, **over)
        r["weather_service_air_temperature"] = first_half if i < half else None
    weather = [{**w, "weather_service_air_temperature": db, "weather_service_air_dew_point_temperature": 5.0} for w in ds.weather]
    cols = list(ds.history_columns)
    if "weather_service_air_temperature" not in {c["name"] for c in cols}:
        cols.append({"name": "weather_service_air_temperature", "type": "double precision", "unit": "DEG_C"})
    return dataclasses.replace(ds, history=rows, weather=weather, equipment=ds.equipment[:1], history_columns=cols)


def _hours(rule):
    ds = _dataset(rule)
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


@pytest.mark.parametrize("rule", sorted(CASES))
def test_gappy_web_column_falls_back_to_site_weather_in_sql_and_pandas(rule):
    sql, pandas = _hours(rule)
    assert sql > 0, "the second half (no web column, site weather in the fault band) must fault in SQL"
    assert pandas == pytest.approx(sql, abs=0.02)
