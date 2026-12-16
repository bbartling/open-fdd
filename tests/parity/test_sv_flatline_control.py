"""#2000: SV-FLATLINE in-control exemption — healthy SAT at setpoint must not fault; a frozen sensor must.

Directed cases on DuckDB (Postgres pack) and the pandas twin. SQL == pandas on every case.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402
from open_fdd.rules.sensor_sweep_catalog import FLATLINE_CONTROL_MAP, load_flatline_control_map  # noqa: E402

HOURS = 3  # past the 1 h flatline window and 5 min confirm
EQ = None


def _hours(*, sat, sat_sp, clg):
    """(SQL, pandas) SV-FLATLINE fault hours for one AHU held at the directed SAT / SP / valve series."""
    global EQ
    ds = generate(0, 1, 1, "basic")
    EQ = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == EQ]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    n = len(rows)
    assert n >= 24, n  # need a full flatline window
    for i, r in enumerate(rows):
        r["operating_status"] = 1.0
        r["supply_fan_operating_status"] = 1.0
        r["supply_fan_command"] = 1.0
        r["discharge_air_temperature"] = float(sat(i, n))
        r["discharge_air_temperature_setpoint"] = None if sat_sp is None else float(sat_sp(i, n))
        r["cooling_valve_position_command"] = None if clg is None else float(clg(i, n))
        r["heating_valve_position_command"] = None
        r["outdoor_air_intake_damper_position_command"] = None
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    # Drop the cached sensor_history so it rebuilds from the edited history.
    ds.__dict__.pop("sensor_history", None)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_rows = ad.run(["SV-FLATLINE"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sat_rows = [r for r in (sql_rows.get("SV-FLATLINE") or []) if r.get("sensor_role") == "discharge_air_temperature"]
    if not sat_rows or sat_rows[0]["fault_hours"] is None:
        sql = 0.0
    else:
        sql = float(sat_rows[0]["fault_hours"])
    pandas_ref = (reference(ds, ["SV-FLATLINE"]).get("SV-FLATLINE") or {}).get(EQ, {})
    per_role = pandas_ref.get("pandas_sensor_fault_hours") or {}
    pd_h = float(per_role.get("discharge_air_temperature") or 0.0)
    return sql, pd_h


def test_control_map_lists_sat_zone_and_chw():
    m = load_flatline_control_map()
    assert set(m) == {"discharge_air_temperature", "zone_air_temperature", "supply_chilled_water_temperature"}
    assert m == FLATLINE_CONTROL_MAP
    assert "cooling_valve_position_command" in m["discharge_air_temperature"]["actuators"]
    assert "outdoor_air_intake_damper_position_command" in m["discharge_air_temperature"]["actuators"]


def test_healthy_sat_at_setpoint_with_moving_valve_does_not_fault():
    """SAT held exactly at SP while the cooling valve moves: in control, not a flatline (#2000)."""
    sql, pandas = _hours(
        sat=lambda i, n: 13.0,
        sat_sp=lambda i, n: 13.0,
        clg=lambda i, n: 10.0 + i * (30.0 / max(n - 1, 1)),
    )
    assert sql == 0.0 and pandas == 0.0, (sql, pandas)


def test_frozen_sat_away_from_setpoint_still_faults():
    """SAT stuck 5 K below SP with a moving valve: still a flatline (not tracking)."""
    sql, pandas = _hours(
        sat=lambda i, n: 8.0,
        sat_sp=lambda i, n: 13.0,
        clg=lambda i, n: 10.0 + i * (30.0 / max(n - 1, 1)),
    )
    assert sql > 1.0 and pandas > 1.0, (sql, pandas)
    assert sql == pytest.approx(pandas, abs=1e-6)


def test_frozen_sat_at_setpoint_without_actuator_motion_still_faults():
    """SAT at SP but the valve never moves: no exemption (conservative)."""
    sql, pandas = _hours(
        sat=lambda i, n: 13.0,
        sat_sp=lambda i, n: 13.0,
        clg=lambda i, n: 25.0,
    )
    assert sql > 1.0 and pandas > 1.0, (sql, pandas)
    assert sql == pytest.approx(pandas, abs=1e-6)


def test_frozen_sat_with_unbound_setpoint_still_faults():
    """No setpoint bound: keep the span-only flatline."""
    sql, pandas = _hours(
        sat=lambda i, n: 13.0,
        sat_sp=None,
        clg=lambda i, n: 10.0 + i * (30.0 / max(n - 1, 1)),
    )
    assert sql > 1.0 and pandas > 1.0, (sql, pandas)
    assert sql == pytest.approx(pandas, abs=1e-6)
