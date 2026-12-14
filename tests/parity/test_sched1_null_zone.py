"""#1951 / #1946: SCHED-1 zone unbound vs hold-asof gaps, SQL == pandas."""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402
from open_fdd.rules import RULES_BY_ID  # noqa: E402
from open_fdd.rules.runner import run_cookbook_rule  # noqa: E402

HOURS = 4
IN_BAND, OUT_OF_BAND = 22.0, 30.0
SAMPLES = HOURS * 3600 // 300


def _dataset(zone, *, drop_zone_column: bool = False):
    """One AHU: unoccupied, fan running; zone temperature from ``zone(i)`` (None = NULL)."""
    ds = generate(0, 1, 1, "basic")
    eid = ds.equipment[0]["equipment_id"]
    cols = [c for c in ds.history_columns if not (drop_zone_column and c["name"] == "zone_air_temperature")]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eid][:SAMPLES]
    for i, r in enumerate(rows):
        r.update(occupancy_status=0.0, supply_fan_operating_status=1, supply_fan_command=1)
        if not drop_zone_column:
            r["zone_air_temperature"] = zone(i)
        else:
            r.pop("zone_air_temperature", None)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1], history_columns=cols)


def _hours(zone, **kw):
    ds = _dataset(zone, **kw)
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["SCHED-1"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows["SCHED-1"][0]["fault_hours"] or 0.0)
    pandas = reference(ds, ["SCHED-1"], params={"require_run_proof": 0})["SCHED-1"][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


def _pandas_fault_count(ds, zone):
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]][:SAMPLES]
    for i, r in enumerate(rows):
        r.update(occupancy_status=0.0, supply_fan_operating_status=1, supply_fan_command=1, zone_air_temperature=zone(i))
    import pandas as pd

    idx = pd.DatetimeIndex(pd.to_datetime([r["ts"] for r in rows], unit="ms", utc=True))
    frame = pd.DataFrame({k: [r.get(k) for r in rows] for k in rows[0]}, index=idx)
    frame.attrs["equipment_id"] = ds.equipment[0]["equipment_id"]
    frame.attrs["equipment_type"] = "AHU"
    rule = RULES_BY_ID["SCHED-1"]
    res = run_cookbook_rule(rule, frame, equipment_id=frame.attrs["equipment_id"], equipment_kind="ahu",
                            poll_seconds=300.0, params_by_rule={"SCHED-1": {"require_run_proof": 0}},
                            require_operational_gates=False)
    mask = res.confirmed_fault
    return int(mask.fillna(False).sum()) if mask is not None else 0


def test_no_zone_column_runs_base_unoccupied_fan():
    sql, pandas = _hours(lambda i: IN_BAND, drop_zone_column=True)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert sql > 2.0, (sql, pandas)


def test_whole_series_null_zone_runs_base_like_unbound():
    sql, pandas = _hours(lambda i: None)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert sql > 2.0, (sql, pandas)
    ds = _dataset(lambda i: None)
    assert _pandas_fault_count(ds, lambda i: None) > SAMPLES // 2


def test_some_null_zone_samples_are_not_assessed_in_both():
    sql_cont, pandas_cont = _hours(lambda i: IN_BAND)
    sql, pandas = _hours(lambda i: None if i % 3 == 0 else IN_BAND)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert sql < sql_cont and pandas < pandas_cont


def test_continuous_in_band_unoccupied_fan_still_faults_in_both():
    sql, pandas = _hours(lambda i: IN_BAND)
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_out_of_band_zone_is_clear_in_both():
    sql, pandas = _hours(lambda i: OUT_OF_BAND)
    assert sql == 0.0 and pandas == 0.0


def test_hold_expiry_stops_in_band_faulting():
    """After MODE_HOLD_SECONDS without a zone reading, in-band time no longer faults."""
    hold_samples = 3600 // 300
    sql, pandas = _hours(lambda i: IN_BAND if i < hold_samples else None)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert sql < 2.0, (sql, pandas)
