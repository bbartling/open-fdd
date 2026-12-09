"""#1912: VAV-7's below-minimum branch has no airflow floor, in SQL and in pandas.

The SQL required flow > FLOW_ON_MIN (11.8 L/s) on that branch; pandas did not, so a box with
near-zero airflow while running faulted only in pandas. A box that is starved below its minimum
is the fault the rule exists for, so the floor is gone from the SQL. FLOW_ON_MIN still gates
nothing in this rule's other branches (pandas never used it there either, bar the shared
air-on test, which the fixed-flow branches keep).
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4          # well past the 15 min confirm time
MIN_FLOW = 50.0    # L/s, the box minimum
RULE = "VAV-7"


def _dataset(flow):
    """One VAV for HOURS hours: run proof on, flow held at ``flow`` L/s, minimum at MIN_FLOW L/s."""
    ds = generate(0, 4, 3, "basic")
    eq = ds.equipment[0]   # the parity datasets hold AHU-shaped frames; the rule only reads its roles
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(operating_status=1.0, discharge_air_volume_flow_rate=flow, discharge_air_volume_flow_rate_minimum=MIN_FLOW)
        # the fan is the run proof (pandas' fan_running gate falls back to airflow > 23.6 L/s only without one)
        r.update(supply_fan_operating_status=1.0, supply_fan_command=1.0)
    return dataclasses.replace(ds, history=rows, equipment=[eq])


def _hours(flow):
    ds = _dataset(flow)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run([RULE])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows[RULE][0]["fault_hours"] or 0.0)
    eid = ds.equipment[0]["equipment_id"]
    pandas = reference(ds, [RULE], params={"require_run_proof": 0})[RULE][eid]["pandas"]
    return sql, float(pandas or 0.0)


@pytest.mark.parametrize("flow", [2.0, 30.0])
def test_below_minimum_faults_in_sql_and_pandas(flow):
    # 2 L/s is under the 11.8 L/s airflow-on floor (SQL missed it); 30 L/s is above it (control)
    sql, pandas = _hours(flow)
    assert pandas > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_at_minimum_is_clear():
    sql, pandas = _hours(MIN_FLOW)
    assert sql == 0.0 and pandas == 0.0
