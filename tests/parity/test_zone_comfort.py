"""#1991: the zone comfort family (ZONE-CO2-HI, ZONE-RH, ZONE-TEMP-SP): SQL == pandas on directed cases.

Each rule faults on a clear violation while occupied, stays quiet on a healthy value, and is not assessed (0 fault hours, as VAV-1)
when the zone is unoccupied, when there is no occupancy model or schedule, or when its input is missing. ZONE-RH on an air handler
(return-air humidity, no zone sensor) is judged only while the supply fan is proven running.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4  # well past the 15 min confirm time

ZONE_COLS = ("zone_air_co2", "zone_air_relative_humidity", "return_air_relative_humidity", "zone_air_temperature",
             "zone_cooling_air_temperature_setpoint", "zone_heating_air_temperature_setpoint", "zone_air_temperature_setpoint",
             "supply_fan_operating_status", "supply_fan_command", "occupancy_status")
# a healthy occupied zone: every input is bound and in range
HEALTHY = dict(zone_air_co2=700.0, zone_air_relative_humidity=45.0, return_air_relative_humidity=45.0, zone_air_temperature=22.0,
               zone_cooling_air_temperature_setpoint=23.0, zone_heating_air_temperature_setpoint=21.0, zone_air_temperature_setpoint=22.0,
               supply_fan_operating_status=1.0, supply_fan_command=1.0, occupancy_status=1.0)


def _dataset(per_row=None, **values):
    """One-equipment history held at HEALTHY plus ``values`` for HOURS hours (a value of None is unbound)."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update({**HEALTHY, **values, **(per_row(i) if per_row else {})})
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(rule: str, per_row=None, **values):
    """(SQL, pandas) fault hours for one equipment held at HEALTHY plus ``values`` for HOURS hours (a value of None is unbound).
    ``per_row(i)`` may return more values for sample i."""
    ds = _dataset(per_row=per_row, **values)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_rows = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    got = sql_rows.get(rule) or []           # no row at all: nothing to assess (an all-NULL input)
    sql = float(got[0]["fault_hours"] or 0.0) if got else 0.0
    pandas = (reference(ds, [rule]).get(rule) or {}).get(ds.equipment[0]["equipment_id"], {}).get("pandas")
    return sql, float(pandas or 0.0)


def _sql_row(rule: str, **values):
    """The single SQL result row (and pandas reference item) for one directed case."""
    ds = _dataset(**values)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        got = ad.run([rule]).get(rule) or []
    finally:
        ad.close()
    assert len(got) == 1, got
    ref = reference(ds, [rule])[rule][ds.equipment[0]["equipment_id"]]
    return got[0], ref


def _faults(rule, **values):
    sql, pandas = _hours(rule, **values)
    assert sql > 0 and pandas > 0, (sql, pandas)
    assert sql == pytest.approx(pandas, abs=0.02)


def _quiet(rule, **values):
    sql, pandas = _hours(rule, **values)
    assert sql == 0.0 and pandas == 0.0, (sql, pandas)


def _null_run_hold(rule, col, bad, extra_null=None):
    """A fault window followed at once by a two hour NULL run of the input: the last value is known for one hour, then unknown (ADR-015)."""
    extra_null = extra_null or {}
    per_hour = 3600 // 300                       # 5-minute grid
    fault_end, null_end = 2 * per_hour, 4 * per_hour

    def row(i):
        if i < fault_end:
            return {col: bad}
        if i < null_end:
            return {col: None, **extra_null}
        return {}

    sql, pandas = _hours(rule, per_row=row)
    assert 2.5 < pandas < 3.1, pandas             # two hours and the hour it is carried, not the second hour of the null run
    assert sql == pytest.approx(pandas, abs=0.02)


# ---- ZONE-CO2-HI -------------------------------------------------------------------------------------------------------

def test_co2_high_while_occupied_faults():
    _faults("ZONE-CO2-HI", zone_air_co2=1500.0)


def test_co2_healthy_has_no_fault():
    _quiet("ZONE-CO2-HI")
    _quiet("ZONE-CO2-HI", zone_air_co2=950.0)  # under the 1000 ppm default
    _faults("ZONE-CO2-HI", zone_air_co2=1050.0)


def test_co2_unoccupied_is_not_assessed():
    _quiet("ZONE-CO2-HI", zone_air_co2=1500.0, occupancy_status=0.0)


def test_co2_without_an_occupancy_source_is_not_assessed():
    """#2008 Option A: no occupancy source is the skip shape, never a 0 h clean pass."""
    row, ref = _sql_row("ZONE-CO2-HI", zone_air_co2=1500.0, occupancy_status=None)
    assert row["fault_hours"] is None and float(row["covered_hours"] or 0.0) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "NOT_ASSESSED_NO_OCCUPANCY", ref


def test_co2_missing_input_is_unknown_not_a_fault():
    """#2026: all-NULL CO2 → SQL fault_hours NULL, covered_hours 0; pandas SKIPPED_MISSING_ROLES."""
    row, ref = _sql_row("ZONE-CO2-HI", zone_air_co2=None)
    assert row["fault_hours"] is None and float(row["covered_hours"]) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "SKIPPED_MISSING_ROLES", ref


# ---- ZONE-RH -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rh", [75.0, 20.0])
def test_rh_out_of_band_while_occupied_faults(rh):
    _faults("ZONE-RH", zone_air_relative_humidity=rh)


def test_rh_in_band_has_no_fault():
    _quiet("ZONE-RH")
    _quiet("ZONE-RH", zone_air_relative_humidity=60.0)  # the band edge is inside


def test_rh_unoccupied_is_not_assessed():
    _quiet("ZONE-RH", zone_air_relative_humidity=75.0, occupancy_status=0.0)


def test_rh_without_an_occupancy_source_is_not_assessed():
    """#2008 Option A: no occupancy source is the skip shape, never a 0 h clean pass."""
    row, ref = _sql_row("ZONE-RH", zone_air_relative_humidity=75.0, occupancy_status=None)
    assert row["fault_hours"] is None and float(row["covered_hours"] or 0.0) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "NOT_ASSESSED_NO_OCCUPANCY", ref


def test_rh_missing_input_is_unknown_not_a_fault():
    """#2026: all-NULL humidity → SQL fault_hours NULL, covered_hours 0; pandas SKIPPED_MISSING_ROLES."""
    row, ref = _sql_row("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=None)
    assert row["fault_hours"] is None and float(row["covered_hours"]) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "SKIPPED_MISSING_ROLES", ref


def test_rh_air_handler_return_air_faults_while_the_fan_runs():
    _faults("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0, supply_fan_operating_status=1.0)


def test_rh_air_handler_fan_off_is_not_assessed():
    _quiet("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0, supply_fan_operating_status=0.0,
           supply_fan_command=0.0)


def test_rh_air_handler_fan_command_stands_in_for_a_missing_status():
    _faults("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0, supply_fan_operating_status=None,
            supply_fan_command=1.0)
    _quiet("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0, supply_fan_operating_status=None,
           supply_fan_command=0.0)


def test_rh_air_handler_with_no_fan_point_is_not_assessed():
    _quiet("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0, supply_fan_operating_status=None,
           supply_fan_command=None)


def test_rh_air_handler_fan_command_below_half_counts_as_running():
    """#1991 review 10: the SQL tested command > 0.5, pandas > 0.05; a 0.3 command with no status gave SQL 0 vs pandas 20.42 h."""
    sql, pandas = _hours("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0,
                         supply_fan_operating_status=None, supply_fan_command=0.3)
    assert sql > 3.0 and sql == pytest.approx(pandas, abs=0.02), (sql, pandas)
    _quiet("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0, supply_fan_operating_status=None,
           supply_fan_command=0.04)


def test_rh_air_handler_with_neither_fan_point_is_not_assessed_in_both_engines():
    """No fan point at all: SQL fault_hours NULL and covered_hours 0; pandas SKIPPED_MISSING_ROLES (never a full-coverage PASS)."""
    row, ref = _sql_row("ZONE-RH", zone_air_relative_humidity=None, return_air_relative_humidity=75.0,
                        supply_fan_operating_status=None, supply_fan_command=None)
    assert row["fault_hours"] is None and float(row["covered_hours"]) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "SKIPPED_MISSING_ROLES", ref


def test_rh_zone_sensor_is_judged_with_the_fan_off():
    _faults("ZONE-RH", zone_air_relative_humidity=75.0, supply_fan_operating_status=0.0, supply_fan_command=0.0)


# ---- ZONE-TEMP-SP ------------------------------------------------------------------------------------------------------

def test_temp_above_cooling_setpoint_plus_tolerance_faults():
    _faults("ZONE-TEMP-SP", zone_air_temperature=26.0)    # 23 + 2.78 = 25.78


def test_temp_below_heating_setpoint_minus_tolerance_faults():
    _faults("ZONE-TEMP-SP", zone_air_temperature=17.0)    # 21 - 2.78 = 18.22


def test_temp_inside_the_tolerance_has_no_fault():
    _quiet("ZONE-TEMP-SP")
    _quiet("ZONE-TEMP-SP", zone_air_temperature=25.0)
    _quiet("ZONE-TEMP-SP", zone_air_temperature=19.0)


def test_a_single_setpoint_judges_both_sides_when_it_is_the_only_one_bound():
    only = dict(zone_cooling_air_temperature_setpoint=None, zone_heating_air_temperature_setpoint=None, zone_air_temperature_setpoint=22.0)
    _faults("ZONE-TEMP-SP", zone_air_temperature=25.0, **only)    # 22 + 2.78 = 24.78
    _faults("ZONE-TEMP-SP", zone_air_temperature=19.0, **only)    # 22 - 2.78 = 19.22
    _quiet("ZONE-TEMP-SP", zone_air_temperature=24.0, **only)


def test_a_side_with_no_setpoint_is_not_judged():
    _quiet("ZONE-TEMP-SP", zone_air_temperature=17.0, zone_heating_air_temperature_setpoint=None, zone_air_temperature_setpoint=None)
    _quiet("ZONE-TEMP-SP", zone_air_temperature=26.0, zone_cooling_air_temperature_setpoint=None, zone_air_temperature_setpoint=None)


def test_temp_no_setpoint_at_all_is_not_assessed():
    _quiet("ZONE-TEMP-SP", zone_air_temperature=30.0, zone_cooling_air_temperature_setpoint=None,
           zone_heating_air_temperature_setpoint=None, zone_air_temperature_setpoint=None)


def test_temp_unoccupied_is_not_assessed():
    _quiet("ZONE-TEMP-SP", zone_air_temperature=26.0, occupancy_status=0.0)


def test_temp_without_an_occupancy_source_is_not_assessed():
    """#2008 Option A: no occupancy source is the skip shape, never a 0 h clean pass."""
    row, ref = _sql_row("ZONE-TEMP-SP", zone_air_temperature=26.0, occupancy_status=None)
    assert row["fault_hours"] is None and float(row["covered_hours"] or 0.0) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "NOT_ASSESSED_NO_OCCUPANCY", ref


def test_temp_missing_input_is_unknown_not_a_fault():
    """#2026: all-NULL temperature → SQL fault_hours NULL, covered_hours 0; pandas SKIPPED_MISSING_ROLES."""
    row, ref = _sql_row("ZONE-TEMP-SP", zone_air_temperature=None)
    assert row["fault_hours"] is None and float(row["covered_hours"]) == 0.0, row
    assert ref["pandas"] is None and ref["status"] == "SKIPPED_MISSING_ROLES", ref


def test_temp_vs_setpoint_does_not_repeat_the_vav1_band():
    """A zone inside VAV-1's fixed band but far from a lowered setpoint faults here and not in VAV-1; the reverse holds for a
    zone outside the band but within the tolerance of a wide setpoint."""
    wide = dict(zone_cooling_air_temperature_setpoint=26.0, zone_heating_air_temperature_setpoint=18.0)
    _quiet("ZONE-TEMP-SP", zone_air_temperature=25.0, **wide)
    assert _hours("VAV-1", zone_air_temperature=25.0, **wide)[0] > 0
    low = dict(zone_cooling_air_temperature_setpoint=18.0, zone_heating_air_temperature_setpoint=15.0)
    _faults("ZONE-TEMP-SP", zone_air_temperature=22.5, **low)
    assert _hours("VAV-1", zone_air_temperature=22.5, **low) == (0.0, 0.0)


def test_rh_fan_test_uses_the_shared_fan_on_placeholder_not_a_literal():
    """#1984: the AHU fan test is `{{FAN_ON_MIN}}` (runtime_defaults.json), as the FAN_STATE_RULES; no 0.05 / 0.5 fan literal."""
    from pathlib import Path

    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "sql" / "fdd"))
    import render_rule  # noqa: E402

    sql = (root / "sql/fdd/postgres/rules/zone_rh.sql").read_text(encoding="utf-8")
    assert "{{> textbook_zone_rh_operating}}" in sql
    expanded = render_rule.load_rule_source("zone_rh.sql")
    assert expanded.count("{{FAN_ON_MIN}}") == 2
    assert "supply_fan_command > 0" not in expanded and "supply_fan_operating_status > 0" not in expanded


def test_co2_null_run_after_a_fault_is_carried_for_one_hour():
    _null_run_hold("ZONE-CO2-HI", "zone_air_co2", 1500.0)


def test_rh_null_run_after_a_fault_is_carried_for_one_hour():
    _null_run_hold("ZONE-RH", "zone_air_relative_humidity", 80.0, {"return_air_relative_humidity": None})


def test_temp_sp_null_run_after_a_fault_is_carried_for_one_hour():
    """Seed 3 edge: a fault window is followed at once by a NULL zone_air_temperature run. The last faulted sample is held for
    one hour (unknown after that is never a fault), not across the whole run to the next real sample."""
    _null_run_hold("ZONE-TEMP-SP", "zone_air_temperature", 80.0)


def test_has_occupancy_spans_rows_with_null_readings():
    """#2026: occupancy present only on NULL-input rows still counts as has_occupancy (SQL partition == pandas column-wide)."""
    per_hour = 3600 // 300

    def row(i):
        # first hour: occupied but reading NULL; rest: high reading but occupancy unbound
        if i < per_hour:
            return {"zone_air_co2": None, "occupancy_status": 1.0}
        return {"zone_air_co2": 1500.0, "occupancy_status": None}

    sql, pandas = _hours("ZONE-CO2-HI", per_row=row)
    # the last occupancy sample counts for one hour, then occupancy is unknown and nothing is judged (ADR-015)
    assert 0.75 < sql < 1.0 and sql == pytest.approx(pandas, abs=0.02), (sql, pandas)
