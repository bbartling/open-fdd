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
    return float(sum(r["fault_hours"] or 0 for r in rows))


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


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("profile", ["basic", "edge", "inject"])
def test_history_on_one_clock_is_unchanged(seed, profile):
    ds = generate(seed, 4, 3, profile)
    assert align_history_rows(ds.history, ds.history_columns) is ds.history


def test_the_pack_ships_the_sql_every_engine_runs():
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
    assert pack["history_align_sql"] == align_select_sql(pack["contract"]["history"])
    assert set(CONTEXT_ROLES) <= {c["name"] for c in pack["contract"]["history"]}
