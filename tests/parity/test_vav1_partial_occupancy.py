"""#1951 / #2059: VAV-1 partial occupancy gaps are unknown (not occupied); has_occupancy is whole-equipment."""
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
IN_BAND = 22.0     # degC, inside the default comfort band


def _dataset(occupancy_fn):
    """One equipment: zone out of band; occupancy from ``occupancy_fn(i)`` (None = gap)."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(zone_air_temperature=ZONE_HOT, occupancy_status=occupancy_fn(i))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _dataset_zone_occ(zone_fn, occupancy_fn):
    """Like ``_dataset`` but zone temperature and occupancy vary per sample."""
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(zone_air_temperature=zone_fn(i), occupancy_status=occupancy_fn(i))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(occupancy_fn):
    ds = _dataset(occupancy_fn)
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


def _run_details(occupancy_fn, *, zone_fn=None):
    ds = _dataset_zone_occ(zone_fn or (lambda _i: ZONE_HOT), occupancy_fn)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["VAV-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    eq = ds.equipment[0]["equipment_id"]
    sql = rows["VAV-1"][0]
    ref = reference(ds, ["VAV-1"])["VAV-1"][eq]
    return sql, ref


def test_partial_occupancy_gaps_are_not_scored_as_occupied():
    """Every third sample missing occupancy while zone is hot: gaps are unknown, not occupied."""
    sql_full, pandas_full = _hours(lambda i: 1.0)
    sql, pandas = _hours(lambda i: None if i % 3 == 0 else 1.0)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert sql < sql_full and pandas < pandas_full


def test_fully_occupied_still_faults_and_agrees():
    sql, pandas = _hours(lambda i: 1.0)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_alternating_occ_and_zone_gaps_match():
    """Occupied samples with zone gaps agree; NULL occupancy gaps stay quiet."""
    sql, pandas = _hours(lambda i: 1.0 if i % 2 == 0 else None)
    assert sql == pytest.approx(pandas, abs=0.02)


def test_sparse_all_null_occupancy_is_not_assessed():
    """#2059: intermittent NULL on every row is still no occupancy source (skip shape, not a silent occupied pass)."""
    sql, ref = _run_details(lambda _i: None)
    assert sql["fault_hours"] is None
    assert float(sql["covered_hours"] or 0.0) == 0.0
    assert ref["pandas"] is None
    assert ref["status"] == "NOT_ASSESSED_NO_OCCUPANCY"


def test_hot_zone_only_on_occupancy_gaps_stays_clear():
    """#2059: NULL occupancy gaps are not occupied; a hot zone on gaps alone never faults."""
    sql, ref = _run_details(
        lambda i: None if i % 3 == 0 else 1.0,
        zone_fn=lambda i: ZONE_HOT if i % 3 == 0 else IN_BAND,
    )
    assert float(sql["fault_hours"] or 0.0) == 0.0
    assert ref["pandas"] == pytest.approx(0.0, abs=0.02)
    assert ref["status"] == "PASS"


