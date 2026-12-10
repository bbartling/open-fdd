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
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
QUIET_ROWS = 12     # one quiet hour keeps the pandas 300 s fan-gate startup off the fault edge


def _dataset(count):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(supply_fan_operating_status=1.0, supply_fan_command=1.0, operating_status=1.0,
                 discharge_air_static_pressure=100.0 if i < QUIET_ROWS else 600.0,
                 discharge_air_static_pressure_reset_request_count=count)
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
