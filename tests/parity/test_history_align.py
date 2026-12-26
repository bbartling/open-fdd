"""Points polled on different device clocks give the same results as points polled together (ADR-019)."""
from __future__ import annotations

import copy
import json
import math

import pytest

from open_fdd.parity import generate
from open_fdd.parity.history_align import (
    CONTEXT_ROLES, MAX_AGE_SECONDS, WEATHER_MAX_AGE_SECONDS, align_history_rows, align_select_sql)
from tests.parity.adapters import ADAPTERS, PACK_PG_PATH, postgres_configured, timescale_configured

ENGINES = [
    "duckdb",
    pytest.param("datafusion", marks=pytest.mark.skipif("datafusion" not in ADAPTERS, reason="datafusion extra")),
    pytest.param("postgres", marks=pytest.mark.skipif(not postgres_configured(), reason="POSTGRES_TEST_URL")),
    pytest.param("timescale", marks=pytest.mark.skipif(not timescale_configured(), reason="PGURL")),
]
WEATHER = [r for r in CONTEXT_ROLES if r.startswith("weather_service_")]
BORROWED = ("operating_status", "air_handling_unit_discharge_air_temperature")
#: A drive on its own controller: the fan's own points, read a few seconds after the rest of the air handler.
DRIVE = ("supply_fan_operating_status", "supply_fan_command", "supply_fan_speed_command")
#: The rules that lost their faults on unaligned timestamps, plus the two that must not move.
NAMED = ["VAV-7", "SV-FLATLINE", "SCHED-247", "SCHED-MOTOR-OFFHRS", "OAT-METEO", "ZONE-RH", "ZONE-TEMP-SP", "PID-HUNT-1",
         "VAV-1", "RESET-1"]


def offset_dataset(ds, moves: dict[str, int]):
    """``ds`` with each role in ``moves`` (role -> ms) sampled that much earlier or later than the equipment's other points."""
    out = copy.deepcopy(ds)
    out.__dict__.pop("_rows_by_equip", None)
    cells: dict[tuple, dict] = {}
    for row in ds.history:
        for name, value in row.items():
            if name in ("equipment_id", "ts"):
                continue
            key = (row["equipment_id"], row["ts"] + (moves.get(name, 0) if value is not None else 0))
            cells.setdefault(key, {"equipment_id": key[0], "ts": key[1]})[name] = value
    names = [c["name"] for c in ds.history_columns]
    out.history = [{**dict.fromkeys(names), **row} for _, row in sorted(cells.items())]
    return out


def run(engine: str, ds, rules=None):
    adapter = ADAPTERS[engine]()
    adapter.load(ds)
    try:
        out = adapter.run(rules)
        assert not adapter.stats["errors"], adapter.stats["errors"]
        return out
    finally:
        getattr(adapter, "close", lambda: None)()


def differences(got, want, tol=1e-6):
    bad = []
    for rule, rows in want.items():
        key = lambda r: (str(r.get("equipment_id")), str(r.get("series_id")), str(sorted(r)))  # noqa: E731
        a, b = sorted(got[rule], key=key), sorted(rows, key=key)
        if len(a) != len(b):
            bad.append((rule, "rows", len(a), len(b)))
            continue
        for x, y in zip(a, b):
            for col in y:
                u, v = x[col], y[col]
                same = u == v or (isinstance(u, (int, float)) and isinstance(v, (int, float)) and math.isclose(u, v, rel_tol=tol, abs_tol=tol))
                if not same:
                    bad.append((rule, x.get("equipment_id"), col, u, v))
    return bad


MOVES = {
    "borrowed proof": dict.fromkeys(BORROWED, -7000),
    "weather 40 ms early": dict.fromkeys(WEATHER, -40),
    "drive on its own controller": dict.fromkeys(DRIVE, -3000),
    "all three": {**dict.fromkeys(BORROWED, -7000), **dict.fromkeys(WEATHER, -40), **dict.fromkeys(DRIVE, -3000)},
}


def total_hours(rows) -> float:
    return float(sum(r.get("fault_hours") or 0 for r in rows))


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", MOVES)
def test_every_rule_matches_the_aligned_fixture(engine, name):
    ds = generate(0, 4, 2, "inject")
    want, got = run(engine, ds), run(engine, offset_dataset(ds, MOVES[name]))
    assert [r for r in NAMED if total_hours(want[r]) == 0] == [], "the fixture has no fault to lose"
    assert differences(got, want) == []


@pytest.mark.parametrize("engine", ENGINES)
def test_a_proof_that_arrives_after_the_poll_keeps_the_faults(engine):
    """Polled 7 s later, the proof on a row is the one from the poll before: at most one poll of drift per change of state."""
    ds = generate(0, 4, 2, "inject")
    want, got = run(engine, ds, NAMED), run(engine, offset_dataset(ds, dict.fromkeys(BORROWED, 7000)), NAMED)
    for rule in NAMED:
        assert total_hours(got[rule]) == pytest.approx(total_hours(want[rule]), rel=0.1, abs=0.5), rule


@pytest.mark.parametrize("name", MOVES)
def test_pandas_reference_agrees_on_offset_points(name):
    from open_fdd.parity.pandas_ref import reference

    ds = generate(0, 4, 2, "inject")
    want, got = reference(ds, NAMED), reference(offset_dataset(ds, MOVES[name]), NAMED)
    for rule, rows in want.items():
        for equip, row in rows.items():
            assert got[rule][equip]["status"] == row["status"], (rule, equip)
            assert got[rule][equip]["pandas"] == pytest.approx(row["pandas"], abs=1e-6), (rule, equip)


@pytest.mark.parametrize("engine", ENGINES)
def test_proof_older_than_the_cap_is_never_a_pass(engine):
    ds = offset_dataset(generate(0, 4, 2, "inject"), {})
    first = min(r["ts"] for r in ds.history)
    for row in ds.history:
        row["operating_status"] = None
    ids = sorted({r["equipment_id"] for r in ds.history})
    blank = dict.fromkeys(c["name"] for c in ds.history_columns)
    ds.history += [{**blank, "equipment_id": e, "ts": first - int(MAX_AGE_SECONDS * 1000) - 1, "operating_status": 1.0} for e in ids]
    ds.history.sort(key=lambda r: (r["equipment_id"], r["ts"]))
    gated = ["VAV-7", "PID-HUNT-1", "SV-FLATLINE"]
    for rule, rows in run(engine, ds, gated).items():
        assert rows and all(r["fault_hours"] is None for r in rows if r.get("series_id") is None), rule
        assert all(not (r["covered_hours"] or 0) for r in rows), rule


SETPOINTS = ("discharge_air_temperature_setpoint", "discharge_air_static_pressure_setpoint", "chilled_water_pressure_delta_setpoint",
             "supply_chilled_water_temperature_setpoint", "zone_air_temperature_setpoint", "zone_cooling_air_temperature_setpoint",
             "zone_heating_air_temperature_setpoint", "discharge_air_volume_flow_rate_minimum")
#: Every rule that compares with one of them.
SETPOINT_RULES = ["AHU-SATDEV", "AHU-DUCTHI", "CHW-2", "CHW-3", "ECON-5", "FC1", "FC7", "FC9", "FC11", "FC13-SAT-HIGH", "FCU-DEADBAND",
                  "RESET-1", "VAV-7", "VLV-1", "ZONE-TEMP-SP"]
RULE_IDS = sorted(json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))["rules"])
SLOW = {
    "proof every 25 min": (BORROWED, 5),
    "setpoints every 30 min": (SETPOINTS, 6),
    "zone and box airflow every 10 min": (("zone_air_temperature", "discharge_air_volume_flow_rate", *SETPOINTS), 2),
}


def without_dead_sensors(ds):
    """``ds`` less AHU-4, whose zone sensor stops for good: a value held by hand there is a sample again and is carried once more."""
    out = copy.deepcopy(ds)
    out.__dict__.pop("_rows_by_equip", None)
    for name in ("history", "equipment", "series", "authorized_series"):
        setattr(out, name, [r for r in getattr(ds, name) if r["equipment_id"] != "AHU-4"])
    return out


def slow_dataset(ds, roles, every: int, held: bool):
    """``ds`` with ``roles`` sampled on every ``every``-th row only; ``held`` writes each sample onto the rows until the next by hand."""
    out = copy.deepcopy(ds)
    out.__dict__.pop("_rows_by_equip", None)
    last: dict[tuple, tuple] = {}
    seen: dict[str, int] = {}
    for row in out.history:
        equip = row["equipment_id"]
        polled = seen.setdefault(equip, 0) % every == 0
        seen[equip] += 1
        for role in roles:
            if polled and row.get(role) is not None:
                last[equip, role] = (row["ts"], row[role])
            row[role] = row.get(role) if polled else None
            sample = last.get((equip, role))
            if held:
                row[role] = sample[1] if sample and row["ts"] - sample[0] <= MAX_AGE_SECONDS * 1000 else None
    return out


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", SLOW)
def test_points_polled_more_slowly_on_the_same_marks_are_carried(engine, name):
    """A slow point lands on the clock's rows every time it is read, so landing on them does not make it part of the clock."""
    ds = without_dead_sensors(generate(0, 4, 2, "inject"))
    roles, every = SLOW[name]
    # What reads a sensor's own samples is not on this list: holding a sample by hand makes a silent sensor look alive to the sweeps, and
    # the host already holds a zone sample for an hour when it computes the zone fraction of SCHED-MOTOR-OFFHRS.
    own_samples = {"SCHED-MOTOR-OFFHRS", *(r for r in RULE_IDS if r.startswith("SV-"))} if "zone_air_temperature" in roles else set()
    rules = [r for r in RULE_IDS if r not in own_samples]
    want = run(engine, slow_dataset(ds, roles, every, held=True), rules)
    assert sum(total_hours(rows) for rows in want.values()) > 0
    assert differences(run(engine, slow_dataset(ds, roles, every, held=False), rules), want) == []


@pytest.mark.parametrize("name", SLOW)
def test_pandas_reference_agrees_on_slow_points(name):
    from open_fdd.parity.pandas_ref import reference

    ds = without_dead_sensors(generate(0, 4, 2, "inject"))
    roles, every = SLOW[name]
    assert reference(slow_dataset(ds, roles, every, held=False), SETPOINT_RULES) == reference(slow_dataset(ds, roles, every, held=True), SETPOINT_RULES)


@pytest.mark.parametrize("engine", ENGINES)
def test_an_unknown_setpoint_is_not_covered_time(engine):
    """Reported once, a setpoint is known for its cap and unknown after it: no fault and no pass there (ADR-015)."""
    ds = generate(0, 4, 2, "inject")
    full, once = run(engine, ds, SETPOINT_RULES), run(engine, slow_dataset(ds, SETPOINTS, 10**6, held=False), SETPOINT_RULES)
    known = MAX_AGE_SECONDS / 3600.0 + 2 * 300 / 3600.0
    for rule, rows in once.items():
        assert rows and total_hours(full[rule]) > 0, rule
        for row in rows:
            judged = row.get("active_hours", row["covered_hours"]) or 0   # time off needs no setpoint
            assert row["fault_hours"] != 0 or judged <= known, (rule, row)


#: Points that stop halfway through the window, in four groups so that every rule loses one input at a time.
SILENCED = (
    ("discharge_air_temperature", "cooling_valve_position_command", "discharge_air_static_pressure", "zone_air_temperature",
     "discharge_air_volume_flow_rate", "supply_chilled_water_temperature"),
    ("mixed_air_temperature", "outdoor_air_intake_damper_position_command", "supply_fan_operating_status", "supply_fan_command",
     "heating_valve_position_command", "damper_position"),
    ("outdoor_air_intake_temperature", "return_air_temperature", "operating_status", "occupancy_status"),
    tuple(WEATHER),
)


def silenced(ds, group: int):
    out = copy.deepcopy(ds)
    out.__dict__.pop("_rows_by_equip", None)
    middle = (min(r["ts"] for r in ds.history) + max(r["ts"] for r in ds.history)) // 2
    for row in out.history:
        if row["ts"] > middle:
            row.update(dict.fromkeys(SILENCED[group]))
    if SILENCED[group] == tuple(WEATHER):
        out.weather = [w for w in out.weather if w["ts"] <= middle]
    return out


@pytest.mark.parametrize("name", ["as polled", "all three", *SLOW, "setpoints once", "silent 0", "silent 1", "silent 2", "silent 3"])
def test_sql_and_pandas_agree_on_every_rule(name):
    """The oracle and the SQL reach the same verdict and hours, also for the sweeps, which read a sensor's own samples."""
    from open_fdd.parity import compare
    from open_fdd.parity.pandas_ref import reference

    ds = generate(0, 4, 2, "inject")
    if name == "all three":
        ds = offset_dataset(ds, MOVES[name])
    elif name in SLOW:
        ds = slow_dataset(ds, *SLOW[name], held=False)
    elif name == "setpoints once":
        ds = slow_dataset(ds, SETPOINTS, 10**6, held=False)
    elif name.startswith("silent"):
        ds = silenced(ds, int(name[-1]))
    verdict = compare(run("duckdb", ds), reference(ds))
    assert (verdict.summary().endswith("OK"), verdict.unexpected_rules) == (True, [])


def test_the_operating_mode_is_known_for_one_hour():
    """Seen once, the mode is known for one hour in FC4, PID-HUNT-1 and VAV-4, wherever its one sample falls between two rows."""
    ds = generate(0, 4, 2, "inject")
    known = []
    for shift in (0, -7000):
        d = copy.deepcopy(ds)
        d.__dict__.pop("_rows_by_equip", None)
        first = {}
        for row in d.history:
            row["operating_mode_status"] = 1.0 if first.setdefault(row["equipment_id"], row["ts"]) == row["ts"] else None
        for engine in ("duckdb",):
            rows = run(engine, offset_dataset(d, {"operating_mode_status": shift}), ["FC4", "PID-HUNT-1", "VAV-4"])
            known.append({(r, x["equipment_id"]): x["covered_hours"] for r, xs in rows.items() for x in xs})
    assert max(known[0].values()) == pytest.approx(1.0, abs=0.1)
    for key, hours in known[0].items():
        assert known[1][key] == pytest.approx(hours, abs=300 / 3600.0 + 1e-6), key


def test_faults_found_while_the_setpoint_was_known_still_count():
    ds = generate(0, 4, 2, "inject")
    half = copy.deepcopy(ds)
    half.__dict__.pop("_rows_by_equip", None)
    middle = (min(r["ts"] for r in ds.history) + max(r["ts"] for r in ds.history)) // 2
    for row in half.history:
        if row["ts"] > middle:
            row["discharge_air_temperature_setpoint"] = None
    for full, part in zip(*(sorted(run("duckdb", d, ["AHU-SATDEV"])["AHU-SATDEV"], key=lambda r: r["equipment_id"]) for d in (ds, half))):
        if full["fault_hours"] is None:   # no fan point on this one
            assert part["fault_hours"] is None
            continue
        assert 0 < part["fault_hours"] < full["fault_hours"]
        assert part["covered_hours"] == pytest.approx(full["covered_hours"] / 2 + 1, abs=0.2)    # and the hour it is carried


@pytest.mark.parametrize("engine", ENGINES)
def test_a_box_without_a_fan_point_is_judged_for_hunting_on_its_borrowed_proof(engine):
    ds = generate(0, 4, 2, "inject")
    own, borrowed, unknown = (copy.deepcopy(ds) for _ in range(3))
    for d in (own, borrowed, unknown):
        d.__dict__.pop("_rows_by_equip", None)
        for row in d.history:
            row["supply_fan_command"] = None
            row["supply_fan_operating_status"] = row["operating_status"] if d is own else None
            if d is unknown:
                row["operating_status"] = None
    want = run(engine, own, ["PID-HUNT-1"])
    assert total_hours(want["PID-HUNT-1"]) > 0
    assert differences(run(engine, borrowed, ["PID-HUNT-1"]), want) == []
    assert all(r["fault_hours"] is None for r in run(engine, unknown, ["PID-HUNT-1"])["PID-HUNT-1"]), "never assumed on"


def _rows(role: str, stamps: list[int]) -> list[dict]:
    rows = {i * 300_000: {"zone_air_temperature": 21.0 + i, "damper_position_command": 40.0} for i in range(24)}
    for t in stamps:
        rows.setdefault(t, {})[role] = float(t)
    return [{"equipment_id": "E", "ts": t, **row} for t, row in sorted(rows.items())]


@pytest.mark.parametrize("edge_ms", [0, 293_000, 292_999, 293_123])   # 293 s: exactly on a row, so the last one is exactly at the cap
@pytest.mark.parametrize("role, cap", [("operating_status", MAX_AGE_SECONDS), ("weather_service_air_temperature", WEATHER_MAX_AGE_SECONDS),
                                       ("supply_fan_operating_status", MAX_AGE_SECONDS)])
def test_a_value_is_carried_forward_only_and_only_up_to_its_cap(role, cap, edge_ms):
    duckdb = pytest.importorskip("duckdb")
    columns = [{"name": "equipment_id", "type": "text"}, {"name": "timestamp_utc", "type": "timestamp"}] + [
        {"name": n, "type": "double"} for n in ("zone_air_temperature", "damper_position_command", role)]
    sample = 3 * 300_000 + 7_000 + edge_ms
    stamps = [7_000, 607_000, sample]   # the first two are off the clock, so the role is, also when the last one lands on a row
    rows = _rows(role, stamps)
    want = {}
    for t in range(0, 24 * 300_000, 300_000):
        latest = max((s for s in stamps if s <= t), default=None)
        want[t] = float(latest) if latest is not None and t - latest <= cap * 1000 else None
    assert None in want.values() and float(sample) in want.values()
    assert {r["ts"]: r.get(role) for r in align_history_rows(rows, columns)} == want
    con = duckdb.connect()
    con.execute(f"CREATE TABLE history (equipment_id VARCHAR, timestamp_utc TIMESTAMPTZ, zone_air_temperature DOUBLE, damper_position_command DOUBLE, {role} DOUBLE)")
    con.executemany("INSERT INTO history VALUES (?, to_timestamp(? / 1000.0), ?, ?, ?)", [
        [r["equipment_id"], r["ts"], r.get("zone_air_temperature"), r.get("damper_position_command"), r.get(role)] for r in rows])
    got = con.execute(f"SELECT CAST(epoch_ms(timestamp_utc) AS BIGINT), {role} FROM ({align_select_sql(columns)})").fetchall()
    assert dict(got) == want


@pytest.mark.parametrize("role", ["supply_fan_operating_status", "operating_status"])
@pytest.mark.parametrize("missing, unknown", [((5, 11, 17), ()), (tuple(range(1, 24, 2)), ()), (tuple(range(8, 24)), range(20, 24))])
def test_a_missed_sample_is_carried_and_an_outage_is_unknown_after_an_hour(role, missing, unknown):
    """The same rule for a lost sample, a slower poll on the same marks and a point that stopped: known for its cap, then not."""
    duckdb = pytest.importorskip("duckdb")
    names = ("zone_air_temperature", "damper_position_command", role)
    columns = [{"name": "equipment_id", "type": "text"}, {"name": "timestamp_utc", "type": "timestamp"}] + [{"name": n, "type": "double"} for n in names]
    rows = _rows(role, [i * 300_000 for i in range(24) if i not in missing])
    aligned = {r["ts"]: r.get(role) for r in align_history_rows(rows, columns)}
    assert [i for i in range(24) if aligned[i * 300_000] is None] == list(unknown)
    con = duckdb.connect()
    con.execute("CREATE TABLE history (equipment_id VARCHAR, timestamp_utc TIMESTAMPTZ, " + ", ".join(f"{n} DOUBLE" for n in names) + ")")
    con.executemany("INSERT INTO history VALUES (?, to_timestamp(? / 1000.0), ?, ?, ?)", [[r["equipment_id"], r["ts"], *(r.get(n) for n in names)] for r in rows])
    assert dict(con.execute(f"SELECT CAST(epoch_ms(timestamp_utc) AS BIGINT), {role} FROM ({align_select_sql(columns)})").fetchall()) == aligned


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("profile", ["basic", "edge", "inject"])
def test_alignment_keeps_every_sample_of_history_on_one_clock(seed, profile):
    ds = generate(seed, 4, 3, profile)
    aligned = align_history_rows(ds.history, ds.history_columns)
    assert len(aligned) == len(ds.history)
    for got, had in zip(aligned, ds.history):
        assert all(got[k] == v or (v != v and got[k] != got[k]) for k, v in had.items() if v is not None and not (v != v and got[k] == got[k]))


def test_the_pack_ships_the_sql_every_engine_runs():
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
    assert pack["history_align_sql"] == align_select_sql(pack["contract"]["history"])
    assert set(CONTEXT_ROLES) <= {c["name"] for c in pack["contract"]["history"]}
