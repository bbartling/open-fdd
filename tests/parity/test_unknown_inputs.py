"""An unknown input is never a pass, and an hour is an hour at every poll rate (ADR-015, ADR-019)."""
from __future__ import annotations

import dataclasses
import json
import math
import random

import pytest

from open_fdd.parity import generate
from tests.parity.adapters import PACK_PG_PATH, postgres_configured
from tests.parity.test_history_align import ENGINES, run

ROOT = PACK_PG_PATH.parents[3]
REGISTRY = {r["rule_id"]: r for r in json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
PACK = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))["rules"]
#: Rules on the shared hold step: a row without a required input earns no covered time.
HELD = sorted(rule for rule, spec in PACK.items() if "inputs_known AS" in spec["sql"])
MIN = 60_000


def one_unit(roles: dict, hours: float = 24, step_min: float = 5, input_point=()):
    """One running unit. ``roles``: role -> value or ``f(hour)``; None (or a missing key) is no sample."""
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]
    names = [c["name"] for c in ds.history_columns]
    start = min(r["ts"] for r in ds.history)
    rows = []
    for i in range(int(hours * 60 / step_min)):
        h = i * step_min / 60
        row = dict.fromkeys(names)
        row.update({k: (v(h) if callable(v) else v) for k, v in {"operating_status": 1.0, **roles}.items()})
        rows.append({**row, "equipment_id": eq["equipment_id"], "ts": start + int(h * 60 * MIN)})
    points = [{"equipment_id": eq["equipment_id"], "role": r, "point_id": f"p-{r}"} for r in input_point]
    out = dataclasses.replace(ds, history=rows, equipment=[eq], weather=[], series=[], sweep_series=[], step_seconds=300)
    out.input_point = points
    return out


def polled(value, every_min: float):
    return lambda h: (value(h) if callable(value) else value) if math.isclose((h * 60) % every_min, 0, abs_tol=1e-6) else None


def row_of(engine, ds, rule):
    return {k: float(v) if hasattr(v, "as_tuple") else v for k, v in run(engine, ds, [rule])[rule][0].items()}


LOW_FLOW = {"discharge_air_volume_flow_rate": lambda h: 30 + 4 * math.sin(h * 2), "supply_fan_operating_status": 1.0}
WARM_ZONE = {"zone_air_temperature": 23.0, "occupancy_status": 1.0}
SETPOINT_BOX = {**LOW_FLOW, **WARM_ZONE, "discharge_air_volume_flow_rate_minimum": 60.0, "zone_air_temperature_setpoint": 20.0}


def test_the_shared_hold_is_in_every_rule_that_requires_a_role():
    own_account = {"AVG-ZONE-TEMP", "FAN-RUNTIME-HOURS", "FAULT-ELAPSED-HOURS", "ZONE-COMFORT-PCT",    # metrics over their one input
                   "FCU-DEADBAND", "FCU-MODE-CYCLE", "FCU-SENSOR-NULL"}                                # tested on their own below
    assert {r for r, spec in REGISTRY.items() if spec["required_roles"]} - set(HELD) == own_account


@pytest.mark.parametrize("engine", ["duckdb"])
def test_a_required_sensor_that_dies_ends_the_covered_time(engine):
    """Known for the hour after its last sample, then unknown: neither a day of PASS nor a day of fault from a sensor that stopped."""
    ds = generate(0, 4, 2, "inject")
    on = {"operating_status": 1.0, "supply_fan_operating_status": 1.0, "supply_fan_command": 1.0, "occupancy_status": 1.0}
    start, bad, judged = min(r["ts"] for r in ds.history), [], 0
    for role in sorted({role for rule in HELD for role in REGISTRY[rule]["required_roles"]} - {"weather_service_air_temperature"}):
        rules = [rule for rule in HELD if role in REGISTRY[rule]["required_roles"]]
        rows = [{**r, **on, **({role: None} if r["ts"] > start + 30 * MIN else {})} for r in ds.history]
        if role == "supply_fan_command":    # the status stands in for it
            rows = [{**r, "supply_fan_operating_status": r[role]} for r in rows]
        dead = dataclasses.replace(ds, history=rows)
        dead.__dict__.pop("_rows_by_equip", None)
        for rule, got in run(engine, dead, rules).items():
            for row in got:
                judged += row["covered_hours"] > 0
                either = rule == "VLV-1" and role in ("discharge_air_temperature_setpoint", "mixed_air_temperature")
                if row["covered_hours"] > (row["fault_hours"] or 0) * either + 1.75 + 2.25 * either:
                    bad.append((rule, role, row["fault_hours"], row["covered_hours"]))
    assert judged > 50 and bad == []


@pytest.mark.parametrize("engine", ENGINES)
def test_a_mapped_setpoint_that_sent_nothing_is_not_a_missing_setpoint(engine):
    setpoints = ("discharge_air_volume_flow_rate_minimum", "zone_air_temperature_setpoint")
    silent = {**SETPOINT_BOX, **dict.fromkeys(setpoints)}
    for rule in ("VAV-7", "ZONE-TEMP-SP"):
        assert row_of(engine, one_unit(SETPOINT_BOX), rule)["fault_hours"] > 20
        assert row_of(engine, one_unit(silent, input_point=setpoints), rule)["covered_hours"] == 0, rule
        assert row_of(engine, one_unit(silent), rule)["covered_hours"] > 20, "no setpoint mapped: judged as before"


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("every", [7, 11, 12, 13, 17, 30])
def test_a_setpoint_is_known_all_day_at_every_poll_rate(engine, every):
    """11 to 13 minutes on 5 minute rows hits about half of them, the band an earlier rule left out."""
    setpoints = ("discharge_air_volume_flow_rate_minimum", "zone_air_temperature_setpoint")
    ds = one_unit({r: v for r, v in SETPOINT_BOX.items() if r not in setpoints})
    start, eq = ds.history[0]["ts"], ds.equipment[0]["equipment_id"]
    blank = dict.fromkeys(c["name"] for c in ds.history_columns)
    rows = {r["ts"]: r for r in ds.history}
    for m in range(0, 24 * 60, every):    # the loader rounds a sample to its 5 minute bucket
        t = start + (m // 5) * 5 * MIN
        rows.setdefault(t, {**blank, "equipment_id": eq, "ts": t}).update({s: SETPOINT_BOX[s] for s in setpoints})
    ds = dataclasses.replace(ds, history=[rows[t] for t in sorted(rows)])
    for rule in ("VAV-7", "ZONE-TEMP-SP"):
        row = row_of(engine, ds, rule)
        assert row["fault_hours"] == pytest.approx(row["covered_hours"], abs=0.2) and row["covered_hours"] > 23.5, rule


@pytest.mark.parametrize("engine", ENGINES)
def test_fixed_airflow_is_an_hour_of_time_at_every_poll_rate(engine):
    """Twelve rows are twelve minutes at a 1 minute poll: a box with normal flow then looked stuck all day."""
    def hours(step, flow):
        ds = one_unit({"discharge_air_volume_flow_rate": flow, "supply_fan_operating_status": 1.0,
                       "discharge_air_volume_flow_rate_minimum": 60.0}, step_min=step)
        return row_of(engine, ds, "VAV-7")["fault_hours"]

    healthy = {step: hours(step, lambda h: 200 + 60 * math.sin(h * 2 * math.pi / 6)) for step in (1, 2, 3, 5, 10, 15)}
    assert max(healthy.values()) - min(healthy.values()) < 2 and max(healthy.values()) < 5, healthy
    stuck = {step: hours(step, 200.0) for step in (1, 5, 15)}
    assert min(stuck.values()) > 22.9, stuck


def airflow_box(flow, every: float, silent_after: float = 24):
    """A box on 5 minute rows whose airflow alone reports every ``every`` minutes, with its raw samples as the host loads them."""
    due = {5 * int(k * every // 5) for k in range(int(24 * 60 / every) + 1)}
    sampled = lambda h: flow(h) if round(h * 60) in due and h <= silent_after else None  # noqa: E731
    ds = one_unit({"discharge_air_volume_flow_rate": sampled, "discharge_air_volume_flow_rate_minimum": 100.0, "supply_fan_operating_status": 1.0})
    ds.series = [{"equipment_id": ds.equipment[0]["equipment_id"], "series_id": "flow", "role": "discharge_air_volume_flow_rate", "unit": "L_PER_SEC"}]
    return ds


def swinging(h):
    return 250 + 60 * math.sin(h * math.pi)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_carried_airflow_is_not_a_fixed_airflow(engine):
    """Alignment repeats the last sample for an hour. Those copies have no deviation: a slow or silent healthy sensor looked fixed."""
    bad = [(every, row_of(engine, airflow_box(swinging, every), "VAV-7")["fault_hours"]) for every in (5, 10, 15, 20, 30, 45, 61, 75, 90, 120)]
    bad += [(every, stop, row_of(engine, airflow_box(swinging, every, stop), "VAV-7")["fault_hours"])
            for every in (5, 20, 45) for stop in (10.5, 11, 11.25, 11.5, 11.75, 12)]
    assert [b for b in bad if b[-1] != 0] == []
    for every in (5, 10, 15, 20, 25, 30):
        assert row_of(engine, airflow_box(lambda h: 200.0, every), "VAV-7")["fault_hours"] > 22, every


@pytest.mark.parametrize("engine", ENGINES)
def test_one_absurd_airflow_value_does_not_stop_the_rule(engine):
    flow = SETPOINT_BOX["discharge_air_volume_flow_rate"]
    ds = one_unit({**SETPOINT_BOX, "discharge_air_volume_flow_rate": lambda h: 1e300 if h == 10 else flow(h)})
    assert row_of(engine, ds, "VAV-7")["fault_hours"] > 22


def flatline(engine, minutes: list[float], value=21.0, role="zone_air_temperature", unit="DEG_C"):
    ds = one_unit({"supply_fan_operating_status": 1.0, role: 21.0})
    eq, start = ds.equipment[0]["equipment_id"], ds.history[0]["ts"]
    sensor = {"equipment_id": eq, "series_id": "s1", "sensor_role": role, "unit": unit}
    ds.sensor_history = [{**sensor, "ts": start + int(m * MIN), "value": value(m / 60) if callable(value) else value} for m in minutes]
    return next(r for r in run(engine, ds, ["SV-FLATLINE"])["SV-FLATLINE"] if r["series_id"] == "s1")


@pytest.mark.parametrize("engine", ENGINES[:-1])    # the Timescale loader takes its sensor series from the wide history
def test_a_stuck_sensor_is_found_or_not_judged_but_never_passes(engine):
    for every in (5, 25, 31, 45, 60, 61, 65):    # an hourly sensor may be one poll late
        assert flatline(engine, [m for m in range(0, 24 * 60, every)])["fault_hours"] > 20, every
    lone = flatline(engine, [m for m in range(0, 24 * 60, 75)])    # no two samples near enough: nothing to compare
    assert lone["fault_hours"] is None and lone["covered_hours"] == 0
    short = flatline(engine, [0, 50, 100])    # three readings can be equal by chance
    assert short["fault_hours"] is None and short["covered_hours"] == 0
    # a healthy sensor read once an hour: two readings on both sides of a peak are equal by chance
    healthy = flatline(engine, [m for m in range(0, 24 * 60, 60)], lambda h: 21 + 0.6 * math.sin((h + 1) * math.pi / 3))
    assert healthy["fault_hours"] == 0 and healthy["covered_hours"] > 20
    rng, at = random.Random(435), [0.0]
    while at[-1] < 23 * 60:
        at.append(at[-1] + rng.uniform(40, 80))
    mixed = flatline(engine, at)
    assert (mixed["fault_hours"] is None) == (mixed["covered_hours"] == 0) and mixed["fault_hours"] != 0


@pytest.mark.parametrize("engine", ENGINES)
def test_a_missed_cooling_sample_is_not_a_mode_change(engine):
    rng = random.Random(1)
    missed = {round(k * 5 / 60, 6) for k in range(288) if rng.random() < 0.2}
    # an hour of silence is needed for alignment to leave the gap: miss it for longer than the cap, several times
    gaps = lambda h: any(a < h < a + 1.5 for a in (2, 6, 10, 14, 18))  # noqa: E731
    both = {"heating_valve_position_command": 60.0, "supply_fan_operating_status": 1.0,
            "cooling_valve_position_command": lambda h: None if gaps(h) or round(h, 6) in missed else 60.0}
    row = row_of(engine, one_unit(both), "FCU-MODE-CYCLE")
    assert row["fault_hours"] == 0 and 20 < row["covered_hours"] < 23
    cycling = {**both, "cooling_valve_position_command": lambda h: 60.0 if int(h) % 2 else 0.0}
    assert row_of(engine, one_unit(cycling), "FCU-MODE-CYCLE")["fault_hours"] > 15
    for silent in ("heating_valve_position_command", "cooling_valve_position_command"):
        got = run(engine, one_unit({**cycling, silent: None}), ["FCU-MODE-CYCLE"])["FCU-MODE-CYCLE"]
        assert not any(r["covered_hours"] for r in got), f"{silent} never reported: nothing to judge"


OFFICE_DAY = {"occupancy_status": lambda h: 1.0 if 8 <= h < 18 else 0.0}
FAULTY_ZONE = {"zone_air_temperature": 26.0, "zone_air_temperature_setpoint": 20.0, "zone_air_relative_humidity": 90.0, "zone_air_co2": 2000.0}
HEALTHY_ZONE = {"zone_air_temperature": 22.0, "zone_air_temperature_setpoint": 22.0, "zone_air_relative_humidity": 45.0, "zone_air_co2": 600.0}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("rule", ["ZONE-TEMP-SP", "ZONE-RH", "ZONE-CO2-HI", "VAV-1"])
def test_unknown_occupancy_is_not_occupied(engine, rule):
    """A silent occupancy point counted as occupied: 6 h of false fault at night, or half a day of PASS nobody could judge."""
    occupied = OFFICE_DAY["occupancy_status"]
    known = {"all day": occupied, "stops at noon": lambda h: occupied(h) if h < 12 else None, "starts at noon": lambda h: occupied(h) if h >= 12 else None}
    covered = {"all day": 24, "stops at noon": 13, "starts at noon": 12}
    faulty = {"all day": 10, "stops at noon": 5, "starts at noon": 6}
    for name, occupancy in known.items():
        for zone, hours in ((HEALTHY_ZONE, 0), (FAULTY_ZONE, faulty[name])):
            row = row_of(engine, one_unit({**zone, "supply_fan_operating_status": 1.0, "occupancy_status": occupancy}), rule)
            assert row["covered_hours"] == pytest.approx(covered[name], abs=0.1), name
            assert row["fault_hours"] == pytest.approx(hours, abs=0.3), name


COARSE = {
    "whole percent": ("zone_air_relative_humidity", "PERCENT_RH", lambda h: round(45 + 5 * math.sin(h * math.pi / 12))),
    "half degrees": ("zone_air_temperature", "DEG_C", lambda h: round((22 + 1.5 * math.sin(h * math.pi / 12)) * 2) / 2),
    "noisy tenths": ("zone_air_relative_humidity", "PERCENT_RH",
                     lambda h: round(41 + 2.4 * math.sin(h * 2 * math.pi / 9) + random.Random(round(h * 60)).uniform(-0.3, 0.3), 1)),
    "tenths": ("zone_air_temperature", "DEG_C", lambda h: round(22 + 1.0 * math.sin(h * math.pi / 3), 1)),
    "two degrees": ("zone_air_temperature", "DEG_C", lambda h: 2.0 * round((22 + 4 * math.sin(h * math.pi / 8)) / 2)),
    "five percent": ("zone_air_relative_humidity", "PERCENT_RH", lambda h: 5.0 * round((45 + 12 * math.sin(h * math.pi / 8)) / 5)),
    # three changes a day, the fewest that still count as moving
    "half degrees, hardly moving": ("zone_air_temperature", "DEG_C", lambda h: round((22 + 0.6 * math.sin(h * math.pi / 12)) * 2) / 2),
}


@pytest.mark.parametrize("engine", ENGINES[:-1])
@pytest.mark.parametrize("sensor", COARSE)
def test_a_healthy_sensor_with_a_coarse_display_is_not_flat(engine, sensor):
    """A slow curve in whole percent stands still for hours: that is its display, not a stuck sensor."""
    role, unit, value = COARSE[sensor]
    for every in (5, 20, 45, 60):
        got = flatline(engine, [m for m in range(0, 1440, every)], value, role, unit)
        assert got["fault_hours"] == 0 and got["covered_hours"] > 22.9, every


@pytest.mark.parametrize("engine", ENGINES[:-1])
def test_a_sensor_that_gets_stuck_during_the_day_is_still_found(engine):
    minutes, coarse = list(range(0, 1440, 5)), COARSE["half degrees"][2]
    later = flatline(engine, minutes, lambda h: coarse(h) if h < 6 else 25.0)
    assert later["fault_hours"] == pytest.approx(9, abs=0.2), "stuck since 6:00; half degrees take nine hours to tell"
    replaced = flatline(engine, minutes, lambda h: 18.0 if h < 12 else 25.0)
    assert replaced["fault_hours"] > 21, "one large jump is not a resolution"


@pytest.mark.parametrize("engine", ENGINES[:-1])
def test_one_odd_reading_does_not_make_a_coarse_sensor_fine(engine):
    """The step was the smallest change of the day: one reading 0.06 K off turned nine hours of waiting into one."""
    for sensor, odd in (("whole percent", 0.3), ("half degrees", 0.06)):
        role, unit, value = COARSE[sensor]
        got = flatline(engine, list(range(0, 1440, 5)), lambda h: value(h) + (odd if abs(h - 10) < 0.01 else 0), role, unit)  # noqa: B023
        assert got["fault_hours"] == 0 and got["covered_hours"] > 22.9, sensor
        # read every minute, averaged over five: every change leaves one value between two steps
        mean = lambda h: sum(value(h + k / 60) for k in range(5)) / 5  # noqa: B023, E731
        assert flatline(engine, list(range(0, 1440, 5)), mean, role, unit)["fault_hours"] == 0, sensor


@pytest.mark.parametrize("engine", ENGINES[:-1])
@pytest.mark.parametrize("jump", [0.5, 1.3, 5.0])
def test_a_sensor_that_only_jumps_once_or_twice_a_day_is_stuck(engine, jump):
    """The jump was read as the size of its display: up to 12 h of waiting, starting again at each jump, so a PASS."""
    minutes = list(range(0, 1440, 5))
    assert flatline(engine, minutes, lambda h: 22 + jump * (h >= 12))["fault_hours"] > 21
    assert flatline(engine, minutes, lambda h: 22 + jump * ((h >= 5) + (h >= 17)))["fault_hours"] > 20
    assert flatline(engine, minutes, lambda h: 22 + jump * (12 <= h < 12.2))["fault_hours"] > 21


@pytest.mark.parametrize("engine", ENGINES[:-1])
@pytest.mark.parametrize("step", [0.5, 1.3])
def test_two_changes_eight_hours_apart_are_not_judged(engine, step):
    """Three even changes a day are healthy. In one of eight hourly windows the third falls on the edge, and the two that are left are
    the same readings as a stuck sensor that jumps twice: neither a fault nor a pass. Longer than its display explains is stuck."""
    minutes = list(range(0, 1440, 5))
    for value in (lambda h: 22 + step * (8 <= h < 16), lambda h: 22 + step * ((h >= 8) + (h >= 16))):
        got = flatline(engine, minutes, value)
        assert got["fault_hours"] is None and got["covered_hours"] == 0
    assert flatline(engine, minutes, lambda h: 22 + step * (7 <= h < 15))["covered_hours"] == 0
    assert flatline(engine, minutes, lambda h: 22 + step * (4 <= h < 14.5))["fault_hours"] > 20
    assert flatline(engine, minutes, lambda h: 22 + 0.2 * (8 <= h < 16))["fault_hours"] > 20, "a display in tenths moves within hours"


COOL_DAY = {"weather_service_air_temperature": 10.0, "weather_service_air_dew_point_temperature": 5.0}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("rule", ["ECON-3", "ECON-6", "ECON-7"])
def test_an_economizer_rule_without_weather_is_not_judged_not_even_for_its_first_sample(engine, rule):
    """The start-up holdoff answered "fine" for the first row before the weather was asked: 5 minutes covered, stored as a pass."""
    unit = {"supply_fan_operating_status": 1.0, "outdoor_air_intake_damper_position_command": 60.0, "cooling_valve_position_command": 40.0}
    known = row_of(engine, one_unit({**unit, **COOL_DAY}), rule)
    assert known["fault_hours"] is not None and known["covered_hours"] > 23
    blind = {"no weather": {}}
    if rule != "ECON-6":    # it compares dry bulb only
        blind["no dew point"] = {"weather_service_air_temperature": 10.0}
    for name, weather in blind.items():
        row = row_of(engine, one_unit({**unit, **weather}), rule)
        assert (row["fault_hours"], row["covered_hours"]) == (None, 0), name


@pytest.mark.parametrize("engine", ENGINES)
def test_a_chiller_without_a_load_input_is_not_assessed(engine):
    chiller = {"chiller_operating_status": 1.0, "chilled_water_pump_operating_status": 1.0}
    row = row_of(engine, one_unit(chiller), "CHW-NOLOAD-1")
    assert (row["fault_hours"], row["covered_hours"], row["status"]) == (None, 0, "SKIPPED_MISSING_ROLES")
    idle = row_of(engine, one_unit({**chiller, "zone_load_satisfied_status": 0.0}), "CHW-NOLOAD-1")
    assert (idle["fault_hours"], idle["status"]) == (0, "PASS") and idle["covered_hours"] > 23


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("every, covered", [(30, 24), (100, 15), (150, 10)])
def test_a_zone_sample_is_known_for_one_hour_not_two(engine, every, covered):
    """VAV-1, SCHED-1 and the zone metrics held a zone sample for an hour of their own after alignment had carried it for one."""
    zone = {"zone_air_temperature": polled(30.0, every), "supply_fan_operating_status": 1.0, "damper_position": 50.0}
    for rule, occupied in (("VAV-1", 1.0), ("SCHED-1", 0.0), ("FAULT-ELAPSED-HOURS", 1.0)):
        got = row_of(engine, one_unit({**zone, "occupancy_status": occupied}), rule)["covered_hours"]
        assert got == pytest.approx(covered, abs=0.9), rule


@pytest.mark.parametrize("engine", ENGINES)
def test_a_silent_run_proof_is_known_for_one_hour(engine):
    ds = one_unit({**SETPOINT_BOX, "operating_status": lambda h: None if 10 < h < 13 else 1.0})
    row = row_of(engine, ds, "VAV-7")
    assert row["covered_hours"] == pytest.approx(22, abs=0.2) and row["fault_hours"] == pytest.approx(row["covered_hours"], abs=0.4)


@pytest.mark.parametrize("rule, healthy, command", [
    ("CMD-1", {"supply_fan_operating_status": 1.0}, "supply_fan_command"),
    ("VLV-1", {"supply_fan_operating_status": 1.0, "discharge_air_temperature": 12.0, "discharge_air_temperature_setpoint": 15.0,
               "mixed_air_temperature": 18.0}, "cooling_valve_position_command")])
def test_a_missing_command_is_no_fault_in_pandas_either(rule, healthy, command):
    from open_fdd.parity.pandas_ref import reference

    on = 1.0 if rule == "CMD-1" else 60.0
    ds = one_unit({**healthy, command: lambda h: None if 5 < h < 9 else on})
    assert row_of("duckdb", ds, rule)["fault_hours"] == 0
    assert reference(ds, [rule])[rule][ds.equipment[0]["equipment_id"]]["pandas"] == 0


@pytest.mark.skipif(not postgres_configured(), reason="POSTGRES_TEST_URL")
def test_postgres_and_duckdb_agree_on_sensors_that_die():
    from tests.parity.test_history_align import differences, silenced

    def plain(rows):
        return [{k: float(v) if hasattr(v, "as_tuple") else v for k, v in row.items()} for row in rows]

    ds = silenced(generate(0, 4, 2, "inject"), 0)
    postgres, duckdb = ({rule: plain(rows) for rule, rows in run(engine, ds).items()} for engine in ("postgres", "duckdb"))
    assert differences(postgres, duckdb) == []
