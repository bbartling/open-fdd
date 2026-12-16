"""#1952: ECON-3 and ECON-7 use one weather source row per sample (equipment web row or site as-of), SQL == pandas."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
CASES = {
    "own_temp_no_dew": (30.0, None, 18.0, 5.0),
    "no_own_uses_site": (None, None, 18.0, 5.0),
}


def _dataset(rule: str, own_t, own_dp, site_t, site_dp):
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(
            operating_status=1.0,
            supply_fan_command=1.0,
            supply_fan_operating_status=1.0,
            outdoor_air_intake_damper_position_command=10,
            cooling_valve_position_command=50,
            weather_service_air_temperature=own_t,
            weather_service_air_dew_point_temperature=own_dp,
        )
    weather = [
        {
            **w,
            "weather_service_air_temperature": site_t,
            "weather_service_air_dew_point_temperature": site_dp,
        }
        for w in ds.weather
    ]
    cols = list(ds.history_columns)
    names = {c["name"] for c in cols}
    for name in ("weather_service_air_temperature", "weather_service_air_dew_point_temperature"):
        if name not in names:
            cols.append({"name": name, "type": "double precision", "unit": "DEG_C"})
    return dataclasses.replace(ds, history=rows, weather=weather, equipment=ds.equipment[:1], history_columns=cols)


def _hours(rule: str, tag: str):
    own_t, own_dp, site_t, site_dp = CASES[tag]
    ds = _dataset(rule, own_t, own_dp, site_t, site_dp)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_h = float(ad.run([rule])[rule][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas_h = float(reference(ds, [rule], params={"require_run_proof": 0})[rule][ds.equipment[0]["equipment_id"]]["pandas"] or 0.0)
    return sql_h, pandas_h


@pytest.mark.parametrize("rule", ["ECON-3", "ECON-7"])
def test_own_dry_bulb_without_dew_matches_sql_and_pandas(rule):
    sql_h, pandas_h = _hours(rule, "own_temp_no_dew")
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h == 0.0


@pytest.mark.parametrize("rule", ["ECON-3", "ECON-7"])
def test_site_row_fills_both_variables_when_own_dry_bulb_missing(rule):
    sql_h, pandas_h = _hours(rule, "no_own_uses_site")
    assert sql_h == pytest.approx(pandas_h, abs=0.02)
    assert sql_h > 0.0
