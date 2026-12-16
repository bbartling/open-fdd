"""#1910: startup holdoff in SQL for rules that pandas already gates with RULE_GATES.

FC7, ECON-1, ECON-5, ECON-6, CHW-3 and CW-OPT-1 landed in #1942. CW-APR-1, CW-FAN-1 and VAV-REHEAT
complete the list: their SQL now has the same `started` / `startup_ok` window.

A hand-built series holds each rule's fault condition for hours. In the fan-start case the fan (or pump) is off for the
first hour, then on: the first 600 s after the start do not count. In the series-start case it is on from the first
sample: the first 600 s of the series do not count either (pandas counts the series start as a start). SQL == pandas in both.
ECON-1 also tests the fan the way pandas does (status first, then command), and CHW-3 the pump > 0.01 gate.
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
OFF_ROWS = 12            # one hour at the 5 min step: the unit is off, then starts
HOLDOFF_H = 600 / 3600.0

#: the fault condition of each rule (SI; valve and damper commands in percent, as the parity dataset), held for the whole series
FAULT = {
    "FC7": dict(discharge_air_temperature=10.0, discharge_air_temperature_setpoint=15.0, heating_valve_position_command=100),
    "ECON-1": dict(outdoor_air_intake_damper_position_command=0.0, outdoor_air_intake_temperature=20.0),
    "ECON-5": dict(preheat_heating_coil_outlet_air_temperature=30.0, discharge_air_temperature_setpoint=15.0,
                   outdoor_air_intake_temperature=5.0, heating_valve_position_command=100),
    "ECON-6": dict(outdoor_air_intake_damper_position_command=100, weather_service_air_temperature=-10.0),
    "CHW-3": dict(supply_chilled_water_temperature=12.0, supply_chilled_water_temperature_setpoint=7.0),
    "CW-OPT-1": dict(supply_condenser_water_temperature=5.0, weather_service_air_wet_bulb_temperature=20.0),
    # #1910 remaining three: hydronic proof (CW) or supply fan (VAV), same 600 s holdoff
    "CW-APR-1": dict(
        supply_condenser_water_temperature=30.0,
        weather_service_air_wet_bulb_temperature=10.0,
        cooling_tower_fan_command=1.0,
    ),
    "CW-FAN-1": dict(
        supply_condenser_water_temperature=30.0,
        weather_service_air_wet_bulb_temperature=10.0,
        cooling_tower_fan_command=1.0,
    ),
    "VAV-REHEAT": dict(
        terminal_unit_heating_valve_position_command=70.0,
        terminal_unit_discharge_air_temperature=15.5,
        terminal_unit_inlet_air_temperature=15.0,
        discharge_air_volume_flow_rate=50.0,
    ),
}
HYDRONIC = {"CHW-3", "CW-OPT-1", "CW-APR-1", "CW-FAN-1"}


def _dataset(rule, off_rows, **extra):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        on = 0.0 if i < off_rows else 1.0
        r.update(operating_status=1.0, **FAULT[rule])
        if rule in HYDRONIC:
            r.update(pump_operating_status=on, chilled_water_pump_command=on)
        else:
            r.update(supply_fan_operating_status=on, supply_fan_command=on)
        r.update(extra)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(rule, ds):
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


@pytest.mark.parametrize("off_rows", [OFF_ROWS, 0], ids=["fan_start", "series_start"])
@pytest.mark.parametrize("rule", sorted(FAULT))
def test_sql_waits_the_startup_holdoff_like_pandas(rule, off_rows):
    sql, pandas = _hours(rule, _dataset(rule, off_rows))
    on_hours = HOURS - off_rows * 300 / 3600.0
    assert 0 < pandas < on_hours - HOLDOFF_H + 0.02          # pandas leaves the holdoff out
    assert sql == pytest.approx(pandas, abs=0.02), f"SQL {sql} h vs pandas {pandas} h"


def test_econ1_fan_is_status_first_like_pandas():
    """The status says off while the command says on: pandas (status first) has no fault, SQL (command first) had."""
    sql, pandas = _hours("ECON-1", _dataset("ECON-1", 0, supply_fan_operating_status=0.0, supply_fan_command=1.0))
    assert pandas == 0.0 and sql == 0.0


def test_chw3_needs_the_pump_command_above_001_like_pandas():
    """The pump status proves the pump on but its command is 0: pandas has no CHW-3 fault, SQL (status only) had."""
    sql, pandas = _hours("CHW-3", _dataset("CHW-3", 0, chilled_water_pump_command=0.0))
    assert pandas == 0.0 and sql == 0.0
