"""TRIM-1 (duct static trim advisory) reads the request count as "at or below request_lo" in SQL and pandas.

SQL and TRIM-3 / TRIM-4 (SQL and pandas) fault when the reset request count is ``<= request_lo`` (default 1); the pandas TRIM-1
twin read ``< request_lo``, so a count of exactly 1 faulted in SQL only. A hand-built series holds a high duct static with
the request count at, below and above the limit: SQL == pandas, and only a count above the limit does not fault.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.policy import compare  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
QUIET_ROWS = 12     # one quiet hour keeps the pandas 300 s fan-gate startup off the fault edge


def _dataset(count, **cols):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(supply_fan_operating_status=1.0, supply_fan_command=1.0, operating_status=1.0,
                 discharge_air_static_pressure=100.0 if i < QUIET_ROWS else 600.0,
                 discharge_air_static_pressure_reset_request_count=count)
        r.update(cols)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


@pytest.mark.parametrize("count,fault", [(0.0, True), (1.0, True), (2.0, False)])
def test_request_count_at_or_below_the_limit_faults_in_sql_and_pandas(count, fault):
    ds = _dataset(count)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["TRIM-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["TRIM-1"][0]["fault_hours"] or 0.0)
    pandas = float(reference(ds, ["TRIM-1"])["TRIM-1"][ds.equipment[0]["equipment_id"]]["pandas"] or 0.0)
    assert sql == pytest.approx(pandas, abs=0.02), f"SQL {sql} h vs pandas {pandas} h"
    assert (pandas > 0) == fault


def _both(ds):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["TRIM-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    ref = reference(ds, ["TRIM-1"])
    return rows["TRIM-1"][0], ref["TRIM-1"][ds.equipment[0]["equipment_id"]], compare(rows, ref)


# the three cases the review directed: a missing input is unknown (not assessed), and a stopped fan is not assessed
@pytest.mark.parametrize("name,cols,status", [
    ("request count NULL", {"discharge_air_static_pressure_reset_request_count": None}, "SKIPPED_MISSING_ROLES"),
    ("measured static NULL, setpoint bound",
     {"discharge_air_static_pressure": None, "discharge_air_static_pressure_setpoint": 400.0}, "SKIPPED_MISSING_ROLES"),
    ("fan status and command 0, run proof 1",
     {"supply_fan_operating_status": 0.0, "supply_fan_command": 0.0, "operating_status": 1.0}, "SKIPPED_EQUIPMENT_OFF"),
])
def test_missing_input_or_stopped_fan_is_not_assessed_in_sql_and_pandas(name, cols, status):
    sql, pandas, verdict = _both(_dataset(0.0, **cols))
    assert pandas["status"] == status, (name, pandas)
    assert pandas["pandas"] is None
    assert not verdict.proof_mismatches, (name, verdict.proof_mismatches)
    if status == "SKIPPED_MISSING_ROLES":
        assert sql["fault_hours"] is None, (name, sql)
        assert float(sql["covered_hours"] or 0.0) == 0.0, (name, sql)
        assert not verdict.diverged, (name, verdict.diverged)
    else:
        assert sql["fault_hours"] is None, (name, sql)
        assert float(sql.get("active_hours") or 0.0) == pytest.approx(0.0, abs=0.02), (name, sql)
        assert verdict.ok and not verdict.diverged, (name, verdict.per_rule, verdict.proof_mismatches)
    assert not verdict.active_hours_mismatches
    print(name, "SQL covered/active", sql.get("covered_hours"), sql.get("active_hours"), "pandas", pandas)


@pytest.mark.parametrize("require_run_proof", (0, 1))
def test_mixed_fan_off_on_active_hours_match_sql(require_run_proof):
    """SQL TRIM-1 proof_active drops fan_on=0 even when operating_status stays 1 (#2124)."""
    from pathlib import Path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sql" / "fdd"))
    import render_rule  # noqa: E402

    ds = _dataset(0.0)
    rows = ds.history
    mid = len(rows) // 2
    rows = [dict(r) for r in rows]
    for i, r in enumerate(rows):
        fan = 1.0 if i >= mid else 0.0
        r.update(supply_fan_operating_status=fan, supply_fan_command=fan, operating_status=1.0)
    ds = dataclasses.replace(ds, history=rows)
    params = {"require_run_proof": require_run_proof}
    ref = reference(ds, ["TRIM-1"], params=params)
    eid = ds.equipment[0]["equipment_id"]
    pa = float(ref["TRIM-1"][eid]["active_hours"])
    rendered = render_rule.render(
        "TRIM-1", ds.step_seconds, overrides={"require_run_proof": require_run_proof},
    )
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql_row = ad.run(["TRIM-1"], rule_sql={"TRIM-1": rendered})["TRIM-1"][0]
    finally:
        ad.close()
    sa = float(sql_row.get("active_hours") or 0)
    assert sa == pytest.approx(pa, abs=0.1), (require_run_proof, sa, pa)


def test_fan_command_between_005_and_05_without_status_is_on_in_sql_and_pandas():
    """#1980: a VFD at 30 % with no status point is running. SQL gated at 0.5 (off), pandas at 0.05 (on): 0 vs 2.5 h (the status-less fan carries the 300 s start-up hold-off)."""
    ds = _dataset(0.0, supply_fan_command=0.3, supply_fan_operating_status=None)
    sql, pandas, verdict = _both(ds)
    assert float(pandas["pandas"]) == pytest.approx(2.5, abs=0.02), pandas
    assert float(sql["fault_hours"]) == pytest.approx(2.5, abs=0.02), sql
    assert verdict.ok and not verdict.diverged and not verdict.proof_mismatches, (verdict.per_rule, verdict.proof_mismatches)
