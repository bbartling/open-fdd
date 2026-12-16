"""#2008 Option A: a required role that is NULL on every row of an equipment is not assessed.

SQL returns fault_hours NULL, covered_hours 0, and no clear timeline rows (the run-proof skip shape).
pandas is SKIPPED_MISSING_ROLES for a missing required role, or NOT_ASSESSED_NO_OCCUPANCY for VAV-1 /
the zone family with no occupancy source. Per-sample NULLs stay not-fault and still covered.
"""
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
PACK = json.loads((ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json").read_text(encoding="utf-8"))
HOURS = 4
FAN = {
    "supply_fan_command": 1.0,
    "supply_fan_operating_status": 1.0,
    "operating_status": 1.0,
    "operating_mode_status": 1.0,
}


def _clip(ds):
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: HOURS * 3600 // ds.step_seconds]
    return eq, rows, dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _run(rule, ds):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run([rule])
        tl_sql = PACK["rules"][rule]["timeline_sql"]
        timeline = ad.sql(tl_sql) if tl_sql else []
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    eq = ds.equipment[0]["equipment_id"]
    sql = (rows.get(rule) or [None])[0]
    ref = reference(ds, [rule])[rule][eq]
    timeline = [r for r in timeline if r.get("equipment_id") == eq]
    return sql, ref, timeline


def _assert_skip(sql, ref, timeline, pandas_status):
    assert sql is not None, "SQL returned no row"
    assert sql["fault_hours"] is None, sql
    assert float(sql["covered_hours"] or 0.0) == 0.0, sql
    assert timeline == [], timeline
    assert ref["pandas"] is None, ref
    assert ref["status"] == pandas_status, ref


def _assert_assessed(sql, ref, timeline, *, faults):
    assert sql is not None and sql["fault_hours"] is not None, sql
    assert float(sql["covered_hours"]) > 0, sql
    assert timeline, "assessed equipment must keep timeline rows"
    assert float(sql["fault_hours"]) == pytest.approx(float(ref["pandas"] or 0.0), abs=0.02)
    assert (float(sql["fault_hours"]) > 0) == faults


# ---- VAV-1 occupancy -----------------------------------------------------------------------------------------------

def test_vav1_no_occupancy_source_is_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    eq, rows, ds = _clip(ds)
    for r in rows:
        r.update(zone_air_temperature=30.0, occupancy_status=None)
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run("VAV-1", ds), "NOT_ASSESSED_NO_OCCUPANCY")


def test_vav1_occupied_out_of_band_still_faults():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(zone_air_temperature=30.0, occupancy_status=1.0)
    ds = dataclasses.replace(ds, history=rows)
    _assert_assessed(*_run("VAV-1", ds), faults=True)


def test_vav1_one_occupancy_sample_is_not_a_whole_equipment_skip():
    """Per-sample NULL occupancy stays as today: the equipment is assessed."""
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for i, r in enumerate(rows):
        r.update(zone_air_temperature=30.0, occupancy_status=None if i == 0 else 1.0)
    ds = dataclasses.replace(ds, history=rows)
    sql, ref, timeline = _run("VAV-1", ds)
    assert sql["fault_hours"] is not None and float(sql["covered_hours"]) > 0, sql
    assert timeline
    assert float(sql["fault_hours"]) == pytest.approx(float(ref["pandas"] or 0.0), abs=0.02)


# ---- FC14 / FC15 coil temperatures ---------------------------------------------------------------------------------

def test_fc14_all_null_coil_temps_are_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(FAN, cooling_valve_position_command=0.0, outdoor_air_intake_damper_position_command=50.0,
                 heating_valve_position_command=0.0, cooling_coil_inlet_air_temperature=None,
                 cooling_coil_outlet_air_temperature=None)
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run("FC14", ds), "SKIPPED_MISSING_ROLES")


def test_fc15_all_null_coil_temps_are_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(FAN, heating_valve_position_command=0.0, outdoor_air_intake_damper_position_command=50.0,
                 cooling_valve_position_command=0.0, heating_coil_inlet_air_temperature=None,
                 heating_coil_outlet_air_temperature=None)
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run("FC15", ds), "SKIPPED_MISSING_ROLES")


def test_fc14_one_null_coil_sample_stays_covered():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for i, r in enumerate(rows):
        enter = None if i == 0 else 18.0
        r.update(FAN, cooling_valve_position_command=0.0, outdoor_air_intake_damper_position_command=50.0,
                 heating_valve_position_command=50.0, cooling_coil_inlet_air_temperature=enter,
                 cooling_coil_outlet_air_temperature=15.0)
    ds = dataclasses.replace(ds, history=rows)
    sql, ref, timeline = _run("FC14", ds)
    assert sql["fault_hours"] is not None, sql
    assert float(sql["covered_hours"]) > 0, sql
    assert timeline


# ---- TRIM-1 request count / static ---------------------------------------------------------------------------------

def test_trim1_all_null_request_count_is_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(FAN, discharge_air_static_pressure=600.0,
                 discharge_air_static_pressure_reset_request_count=None)
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run("TRIM-1", ds), "SKIPPED_MISSING_ROLES")


def test_trim1_all_null_measured_static_is_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(FAN, discharge_air_static_pressure=None,
                 discharge_air_static_pressure_reset_request_count=0.0)
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run("TRIM-1", ds), "SKIPPED_MISSING_ROLES")


# ---- VAV-REHEAT-LEAK airflow ---------------------------------------------------------------------------------------

def test_vav_reheat_leak_all_null_airflow_is_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(FAN, terminal_unit_heating_valve_position_command=0.0,
                 terminal_unit_inlet_air_temperature=13.0,
                 terminal_unit_discharge_air_temperature=17.0,
                 discharge_air_volume_flow_rate=None)
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run("VAV-REHEAT-LEAK", ds), "SKIPPED_MISSING_ROLES")


def test_zone_family_no_occupancy_source_is_the_skip_shape():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(zone_air_temperature=30.0, zone_air_co2=1500.0, zone_air_relative_humidity=75.0,
                 return_air_relative_humidity=75.0, occupancy_status=None,
                 zone_cooling_air_temperature_setpoint=23.0, zone_heating_air_temperature_setpoint=21.0)
    ds = dataclasses.replace(ds, history=rows)
    for rule in ("ZONE-CO2-HI", "ZONE-RH", "ZONE-TEMP-SP"):
        _assert_skip(*_run(rule, ds), "NOT_ASSESSED_NO_OCCUPANCY")


# ---- ECON-4 / OA-1 required temperatures ---------------------------------------------------------------------------

def _null_weather(ds):
    for w in ds.weather:
        w["weather_service_air_temperature"] = None
        w["outdoor_air_intake_temperature"] = None
    return ds


def test_low_oa_all_null_required_temp_is_the_skip_shape():
    """MAT and RAT have no weather fallback. Outdoor air skips only when BAS and web weather are both absent."""
    for rule in ("ECON-4", "OA-1"):
        for role in ("mixed_air_temperature", "return_air_temperature"):
            ds = generate(0, 1, 1, "basic")
            _, rows, ds = _clip(ds)
            for r in rows:
                r.update(FAN, outdoor_air_intake_damper_position_command=50.0)
                r[role] = None
            ds = dataclasses.replace(ds, history=rows)
            _assert_skip(*_run(rule, ds), "SKIPPED_MISSING_ROLES")


def test_low_oa_no_oat_sensor_weather_present_matches_pandas():
    """No BAS outdoor-air sensor, web weather present: both engines assess the effective OA value."""
    for rule in ("ECON-4", "OA-1"):
        ds = generate(0, 1, 1, "basic")
        _, rows, ds = _clip(ds)
        assert ds.weather and any(w.get("weather_service_air_temperature") is not None for w in ds.weather)
        for r in rows:
            r.update(FAN, outdoor_air_intake_damper_position_command=50.0)
            r["outdoor_air_intake_temperature"] = None
            r["weather_service_air_temperature"] = None
        ds = dataclasses.replace(ds, history=rows)
        sql, ref, timeline = _run(rule, ds)
        assert ref["status"] != "SKIPPED_MISSING_ROLES", (rule, ref)
        assert sql["fault_hours"] is not None, (rule, sql)
        assert float(sql["covered_hours"]) > 0, (rule, sql)
        assert timeline
        assert float(sql["fault_hours"]) == pytest.approx(float(ref["pandas"] or 0.0), abs=0.02)


def test_low_oa_no_oat_sensor_and_no_weather_is_the_skip_shape():
    for rule in ("ECON-4", "OA-1"):
        ds = generate(0, 1, 1, "basic")
        _, rows, ds = _clip(ds)
        for r in rows:
            r.update(FAN, outdoor_air_intake_damper_position_command=50.0)
            r["outdoor_air_intake_temperature"] = None
            r["weather_service_air_temperature"] = None
        ds = _null_weather(dataclasses.replace(ds, history=rows))
        _assert_skip(*_run(rule, ds), "SKIPPED_MISSING_ROLES")


def test_low_oa_one_null_temp_sample_stays_covered():
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for i, r in enumerate(rows):
        r.update(FAN, outdoor_air_intake_damper_position_command=50.0)
        if i == 0:
            r["mixed_air_temperature"] = None
    ds = dataclasses.replace(ds, history=rows)
    for rule in ("ECON-4", "OA-1"):
        sql, ref, timeline = _run(rule, ds)
        assert sql["fault_hours"] is not None, (rule, sql)
        assert float(sql["covered_hours"]) > 0, (rule, sql)
        assert timeline
        assert float(sql["fault_hours"]) == pytest.approx(float(ref["pandas"] or 0.0), abs=0.02)


def test_vav_reheat_leak_zero_airflow_is_not_the_skip_shape():
    """COALESCE(flow, 0) still applies per sample: a bound zero-flow series is assessed, not skipped."""
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(FAN, terminal_unit_heating_valve_position_command=0.0,
                 terminal_unit_inlet_air_temperature=13.0,
                 terminal_unit_discharge_air_temperature=17.0,
                 discharge_air_volume_flow_rate=0.0)
    ds = dataclasses.replace(ds, history=rows)
    sql, ref, timeline = _run("VAV-REHEAT-LEAK", ds)
    assert sql["fault_hours"] is not None, sql
    assert float(sql["covered_hours"]) > 0, sql
    assert float(sql["fault_hours"]) == pytest.approx(float(ref["pandas"] or 0.0), abs=0.02)
    assert float(sql["fault_hours"]) == 0.0
    assert timeline


# ---- Remaining families moved onto shared fragments (#1943) ---------------------------------------------------------
# One directed case per family: null every sample of one required role → SQL skip shape == pandas SKIPPED_MISSING_ROLES.

@pytest.mark.parametrize(
    "rule,role,extra",
    [
        ("AHU-SATDEV", "discharge_air_temperature", FAN),
        ("CHW-1", "supply_chilled_water_temperature", FAN),
        ("CW-OPT-1", "supply_condenser_water_temperature", FAN),
        ("DMP-1", "outdoor_air_intake_damper_position_command", FAN),
        ("ECON-1", "outdoor_air_intake_damper_position_command", FAN),
        ("FC2", "mixed_air_temperature", FAN),
        ("FCU-HTG-COIL", "discharge_air_temperature", FAN),
        ("HP-1", "discharge_air_temperature", FAN),
        ("RESET-1", "discharge_air_temperature_setpoint", FAN),
        ("TRIM-3", "supply_hot_water_temperature", FAN),
        ("VAV-5", "discharge_air_volume_flow_rate", FAN),
        ("VAV-7", "discharge_air_volume_flow_rate", FAN),
        ("VAV-REHEAT", "terminal_unit_heating_valve_position_command", {
            **FAN,
            "terminal_unit_discharge_air_temperature": 20.0,
            "terminal_unit_inlet_air_temperature": 13.0,
            "discharge_air_volume_flow_rate": 200.0,
        }),
        ("VLV-1", "cooling_valve_position_command", FAN),
        ("AHU-SIMUL", "heating_valve_position_command", FAN),
        ("XS-MIX", "mixed_air_temperature", FAN),
        ("CMD-1", "supply_fan_operating_status", {"supply_fan_command": 1.0, **{k: FAN[k] for k in ("operating_status", "operating_mode_status")}}),
        ("SCHED-1", "occupancy_status", {"supply_fan_operating_status": 1.0}),
        ("AHU-DUCTHI", "discharge_air_static_pressure_setpoint", FAN),
        ("FC4", "outdoor_air_intake_damper_position_command", FAN),
        ("FCU-CLG-COIL", "zone_air_temperature", FAN),
    ],
)
def test_remaining_family_all_null_required_role_is_the_skip_shape(rule, role, extra):
    ds = generate(0, 1, 1, "basic")
    _, rows, ds = _clip(ds)
    for r in rows:
        r.update(extra)
        r[role] = None
    ds = dataclasses.replace(ds, history=rows)
    _assert_skip(*_run(rule, ds), "SKIPPED_MISSING_ROLES")
