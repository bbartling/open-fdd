"""#1911: VAV-1 with no occupancy point is NOT assessed in SQL and pandas (SQL used to score the zone as occupied)."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4          # well past the confirm time
ZONE_HOT = 30.0    # degC, above the 23.89 degC band top


def _dataset(occupancy):
    """One equipment for HOURS hours: the zone held out of band, occupancy_status fixed at ``occupancy`` (None = no point)."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(zone_air_temperature=ZONE_HOT, occupancy_status=occupancy)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(occupancy):
    ds = _dataset(occupancy)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["VAV-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["VAV-1"][0]["fault_hours"] or 0.0)
    pandas = reference(ds, ["VAV-1"])["VAV-1"][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def test_no_occupancy_point_is_not_assessed_in_sql_and_pandas():
    """#2008 Option A: no occupancy source is the skip shape (NULL hours), never a 0 h clean pass."""
    ds = _dataset(None)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["VAV-1"])
    finally:
        ad.close()
    sql = rows["VAV-1"][0]
    ref = reference(ds, ["VAV-1"])["VAV-1"][ds.equipment[0]["equipment_id"]]
    assert sql["fault_hours"] is None
    assert float(sql["covered_hours"] or 0.0) == 0.0
    assert ref["pandas"] is None
    assert ref["status"] == "NOT_ASSESSED_NO_OCCUPANCY"


def test_occupied_zone_out_of_band_faults_in_sql_and_pandas():
    sql, pandas = _hours(1.0)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_unoccupied_zone_is_clear_in_sql_and_pandas():
    sql, pandas = _hours(0.0)
    assert sql == 0.0 and pandas == 0.0
