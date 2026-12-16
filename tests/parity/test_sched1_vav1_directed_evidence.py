"""Directed SCHED-1 / VAV-1 cases for release notes (#1951). SQL == pandas on head."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

HOURS = 4
SAMPLES = HOURS * 3600 // 300
IN_BAND, HOT = 22.0, 30.0


def _sched_rows(zone):
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][:SAMPLES]
    for i, r in enumerate(rows):
        r.update(occupancy_status=0.0, supply_fan_operating_status=1, supply_fan_command=1,
                 zone_air_temperature=zone(i))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _vav_rows(zone, occ):
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][:SAMPLES]
    for i, r in enumerate(rows):
        r.update(zone_air_temperature=zone(i), occupancy_status=occ(i))
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _run(ds, rule):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql = float(ad.run([rule])[rule][0]["fault_hours"] or 0.0)
    finally:
        ad.close()
    pandas = reference(ds, [rule], params={"require_run_proof": 0})[rule][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def test_sched1_directed_matrix_matches():
    cases = {
        "every_third_zone_null": lambda i: None if i % 3 == 0 else IN_BAND,
        "all_zone_null_unbound_base": lambda i: None,
        "continuous_in_band": lambda i: IN_BAND,
    }
    for _name, zone in cases.items():
        sql, pandas = _run(_sched_rows(zone), "SCHED-1")
        assert sql == pytest.approx(pandas, abs=0.02), (_name, sql, pandas)


def test_vav1_partial_occupancy_directed():
    sql, pandas = _run(
        _vav_rows(lambda i: HOT, lambda i: None if i % 3 == 0 else 1.0),
        "VAV-1",
    )
    assert sql == pytest.approx(pandas, abs=0.02)
