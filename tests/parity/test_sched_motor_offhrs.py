"""SCHED-MOTOR-OFFHRS: the DuckDB rendering of the Postgres pack and the pandas twin agree on fault and covered time.

zone_satisfied_fraction is a PERCENT 0-100 input here (the FDD hook computes it, see tests/test_sql_zone_fraction.py), and
ZONE_SAT_FRACTION is the 0-1 rule parameter (default 0.5). Edge cases: the threshold is inclusive, an unknown input is not
assessed (never a fault, never covered time), a gap longer than MAX_GAP_HOURS is unknown, a status outranks a command.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from open_fdd.rules import run_rule

ROOT = Path(__file__).resolve().parents[2]
PACK = json.loads((ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json").read_text(encoding="utf-8"))
T0 = 1767225600000  # 2026-01-01T00:00:00Z
STEP = 300_000
N = 37  # three hours at five minutes

PROOF = ("supply_fan_operating_status", "supply_fan_command")


def _case(name, *, occ=0.0, frac=80.0, status=1.0, cmd=None, drop=(), nulls=None, null_frac_until=0, sat=0.5):
    rows = []
    for i in range(N):
        if i in drop:
            continue
        r = {"ts": T0 + i * STEP, "occupancy_status": occ, "zone_satisfied_fraction": None if i < null_frac_until else frac,
             "supply_fan_operating_status": status, "supply_fan_command": cmd}
        for k in (nulls or ()):
            r[k] = None
        rows.append(r)
    return {"equipment_id": name, "rows": rows, "sat": sat}   # sat: ZONE_SAT_FRACTION (0-1)


CASES = [
    _case("fault_all"),
    _case("occupied", occ=1.0),
    _case("occupied_edge", occ=0.05),                       # <= 0.05 is unoccupied
    _case("occupied_just_above", occ=0.06),
    _case("frac_edge_inclusive", frac=50.0),
    _case("frac_just_below", frac=49.99),
    _case("frac_3_of_10_zones_at_0_30", frac=30.0, sat=0.30),   # 3 of 10 zones = 30.0 percent: must fault
    _case("frac_float_edge_0_28", frac=28.0, sat=0.28),         # 100.0 * 0.28 = 28.000000000000004: the 1e-9 guard keeps it a fault
    _case("zero_zones_unknown_fraction", frac=None),        # no valid zone: NULL, not assessed
    _case("motor_off", status=0.0),
    _case("status_outranks_command", status=0.0, cmd=1.0),
    _case("command_only_on", status=None, cmd=1.0),
    _case("command_only_off", status=None, cmd=0.0),
    _case("no_proof_at_all", status=None, cmd=None),
    _case("unknown_occupancy", occ=None),
    _case("leading_null_fraction", null_frac_until=18),     # unknown zone fraction for the first 18 samples: not covered time (fault_pct 100)
    _case("gap_breaks_streak", drop=range(10, 20)),         # 50 min with no sample: > MAX_GAP_HOURS? (no: 55 min, held)
    _case("long_gap", drop=range(8, 30)),                   # 115 min: unknown time, not fault, not covered
]


@pytest.fixture(scope="module")
def duck():
    duckdb = pytest.importorskip("duckdb")
    from adapters import DUCKDB_HELPERS_SQL

    con = duckdb.connect(":memory:")
    con.execute("SET TimeZone = 'UTC'")
    con.execute(DUCKDB_HELPERS_SQL)
    cols = PACK["contract"]["history"]
    ddl = ", ".join(f'"{c["name"]}" {"TIMESTAMPTZ" if c["type"] == "timestamp" else "VARCHAR" if c["type"] == "text" else "DOUBLE"}'
                    for c in cols)
    con.execute(f"CREATE TABLE history ({ddl})")
    for case in CASES:
        con.executemany(
            "INSERT INTO history (equipment_id, timestamp_utc, occupancy_status, zone_satisfied_fraction, "
            "supply_fan_operating_status, supply_fan_command) VALUES (?, ?, ?, ?, ?, ?)",
            [(case["equipment_id"], datetime.fromtimestamp(r["ts"] / 1000, tz=timezone.utc),
              None if r["occupancy_status"] is None else str(r["occupancy_status"]), r["zone_satisfied_fraction"],
              r["supply_fan_operating_status"], r["supply_fan_command"]) for r in case["rows"]],
        )
    import sys
    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule

    rows = {}
    for sat in sorted({c["sat"] for c in CASES}):   # one rendering per ZONE_SAT_FRACTION value
        sql = PACK["rules"]["SCHED-MOTOR-OFFHRS"]["sql"] if sat == 0.5 else render_rule.render("SCHED-MOTOR-OFFHRS", 300, overrides={"zone_sat_fraction": sat})
        cur = con.execute(sql)
        names = [d[0] for d in cur.description]
        mine = {c["equipment_id"] for c in CASES if c["sat"] == sat}
        rows.update({r[0]: dict(zip(names, r)) for r in cur.fetchall() if r[0] in mine})
    con.close()
    return rows


def _pandas(case):
    df = pd.DataFrame(case["rows"])
    df.index = pd.to_datetime(df.pop("ts"), unit="ms", utc=True)
    df = df.astype(float)
    df.attrs["equipment_id"] = case["equipment_id"]
    df.attrs["equipment_type"] = "ahu"
    return run_rule("SCHED-MOTOR-OFFHRS", df, params={"zone_sat_fraction": case["sat"] * 100.0, "confirm_min": 30.0})


def _fault_seconds(res, case):
    """Hours of confirmed fault samples under the same forward hold + gap rule as SQL (1 h max gap)."""
    ts = [r["ts"] for r in case["rows"]]
    conf = res.confirmed_fault
    total = 0.0
    for i in range(len(ts) - 1):
        dt = (ts[i + 1] - ts[i]) / 1000.0
        if 0 < dt <= 3600.0 and conf is not None and bool(conf.iloc[i]):
            total += dt
    return total / 3600.0


@pytest.mark.parametrize("case", CASES, ids=[c["equipment_id"] for c in CASES])
def test_pandas_matches_duckdb(duck, case):
    row = duck[case["equipment_id"]]
    res = _pandas(case)
    if res.status == "SKIPPED_MISSING_ROLES":
        # an input has no value anywhere: pandas skips before the rule runs; SQL has nothing assessed
        assert not row["covered_hours"] and not row["fault_hours"]
        return
    assert math.isclose(_fault_seconds(res, case), float(row["fault_hours"] or 0.0), abs_tol=1e-9), (
        _fault_seconds(res, case), row)
    # the rule's own reported fault_hours (rounded to 0.01 h) is the SQL value
    assert math.isclose(float(res.fault_hours or 0.0), float(row["fault_hours"] or 0.0), abs_tol=0.005), (res.fault_hours, row)


def test_fault_pct_denominator_is_assessed_time_only(duck):
    """37 samples, the first 18 with an unknown zone fraction: 1.5 h assessed (covered) time in SQL; fault_pct divides by it in both."""
    case = next(c for c in CASES if c["equipment_id"] == "leading_null_fraction")
    row, res = duck["leading_null_fraction"], _pandas(case)
    assert float(row["covered_hours"]) == pytest.approx(1.5)
    assert float(row["fault_hours"]) == pytest.approx(float(res.fault_hours), abs=0.005)
    assert float(row["fault_pct"]) == pytest.approx(100.0 * float(row["fault_hours"]) / 1.5)
    assert res.fault_pct == pytest.approx(float(row["fault_pct"]), abs=0.5), "the pandas denominator excludes the unknown-fraction samples, as SQL covered time does"


def test_expected_values(duck):
    h = lambda n, k: float(duck[n][k] or 0.0)  # noqa: E731
    # 3 h of data; a streak confirms once its elapsed time (this sample included) reaches 30 min: 31 of 36 intervals
    assert h("fault_all", "covered_hours") == pytest.approx(3.0)
    assert h("fault_all", "fault_hours") == pytest.approx(155 / 60)
    for name in ("occupied", "occupied_just_above", "frac_just_below", "motor_off", "status_outranks_command", "command_only_off"):
        assert h(name, "fault_hours") == 0.0, name
        assert h(name, "covered_hours") == pytest.approx(3.0), name
    for name in ("occupied_edge", "frac_edge_inclusive", "command_only_on", "frac_3_of_10_zones_at_0_30", "frac_float_edge_0_28"):
        assert h(name, "fault_hours") == pytest.approx(155 / 60), name
    for name in ("zero_zones_unknown_fraction", "no_proof_at_all", "unknown_occupancy"):
        assert h(name, "fault_hours") == 0.0 and h(name, "covered_hours") == 0.0, name
    # a 115 minute hole is unknown time: neither fault nor covered
    assert h("long_gap", "covered_hours") < 3.0 - 115 / 60 + 0.1


def test_motor_proof_lists_follow_run_proof_json():
    """The SQL CASE order and the pandas tuples are the ranked list of sql/fdd/run_proof.json (status, then command)."""
    import json
    import re
    from pathlib import Path

    from open_fdd.rules import cookbook_catalog as cb

    root = Path(__file__).resolve().parents[2]
    own = json.loads((root / "sql/fdd/run_proof.json").read_text(encoding="utf-8"))["own"]
    assert list(cb.SCHED_MOTOR_STATUS_ROLES) == own["status"]
    assert list(cb.SCHED_MOTOR_COMMAND_ROLES) == own["command"]
    rule_sql = (root / "sql/fdd/postgres/rules/sched_motor_offhrs.sql").read_text(encoding="utf-8")
    base_frag = (root / "sql/fdd/postgres/fragments/textbook_sched_motor_base.sql").read_text(encoding="utf-8")
    sql = rule_sql + "\n" + base_frag
    order = re.findall(r"WHEN (\w+) IS NOT NULL THEN CASE WHEN", sql)
    assert order == own["status"] + own["command"]
