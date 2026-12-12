"""#1891: SV-STALE's declared-series path (``sweep_series``) gives the same per-series fault hours in pandas and SQL.

``generate(declared_series=True)`` declares every bound series over its equipment's history window, except two:
``mixed_air_temperature`` of the last equipment was fetched but returned no sample (it faults for its whole window),
and ``zone_air_temperature`` of the first equipment is requested wider than its data (the missing leading and trailing
time counts). The published datasets leave ``sweep_series`` empty and keep their hashes (test_parity_package.py).
"""
from __future__ import annotations

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate, published_hashes  # noqa: E402
from open_fdd.parity.dataset import (EMPTY_DECLARED, SWEEP_LEAD_S, SWEEP_TAIL_S,  # noqa: E402
                                     WIDE_DECLARED)
from open_fdd.parity.pandas_ref import reference  # noqa: E402
from open_fdd.parity.policy import Policy  # noqa: E402

STALE_AFTER_H = 0.5
POLICY = Policy.default()


def _run(ds, with_pandas=True):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run(["SV-STALE"])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = {}
    for r in rows["SV-STALE"]:
        sql[(r["equipment_id"], r["sensor_role"])] = r
    return sql, reference(ds, ["SV-STALE"])["SV-STALE"] if with_pandas else None


@pytest.fixture(scope="module", params=["basic", "edge"])
def runs(request):
    declared = generate(0, 2, 1, request.param, declared_series=True)   # 2 equipment x 1 day keeps the pandas leg to seconds
    plain = generate(0, 2, 1, request.param)
    return declared, _run(declared), _run(plain, with_pandas=False)


def _windows(ds):
    return {(r["equipment_id"], r["sensor_role"]): (r["window_start"], r["window_end"]) for r in ds.sweep_series}


def test_declared_dataset_shape(runs):
    ds, _, _ = runs
    by_key = _windows(ds)
    assert len(ds.sweep_series) == len(ds.series)
    first, last = ds.equipment[0]["equipment_id"], ds.equipment[-1]["equipment_id"]
    assert all(row.get(EMPTY_DECLARED) is None for row in ds.history if row["equipment_id"] == last)
    lo, hi = by_key[(first, "outdoor_air_intake_temperature")]
    wlo, whi = by_key[(first, WIDE_DECLARED)]
    assert (lo - wlo) / 1000 == SWEEP_LEAD_S and (whi - hi) / 1000 == SWEEP_TAIL_S


def test_pandas_equals_sql_per_series(runs):
    ds, (sql, pandas), _ = runs
    by_equip = {}
    for (equip, role), row in sql.items():
        by_equip.setdefault(equip, {})[role] = float(row["fault_hours"] or 0.0)
    for equip, roles in by_equip.items():
        p = pandas[equip]
        assert set(p["pandas_sensor_fault_hours"]) == {r for r, h in roles.items()}, (equip, roles, p)
        for role, hours in roles.items():
            tol = POLICY.sensor_abs_tol_h + POLICY.sensor_rel_tol * abs(hours)
            assert abs(hours - p["pandas_sensor_fault_hours"][role]) <= tol, (equip, role, hours, p)


def test_empty_declared_series_faults_for_its_whole_window(runs):
    ds, (sql, pandas), _ = runs
    last = ds.equipment[-1]["equipment_id"]
    lo, hi = _windows(ds)[(last, EMPTY_DECLARED)]
    window_h = (hi - lo) / 3_600_000.0
    row = sql[(last, EMPTY_DECLARED)]
    assert row["covered_hours"] == pytest.approx(window_h)
    assert row["fault_hours"] == pytest.approx(window_h - STALE_AFTER_H)
    assert pandas[last]["pandas_sensor_fault_hours"][EMPTY_DECLARED] == pytest.approx(window_h - STALE_AFTER_H)


def test_wide_window_counts_the_missing_leading_and_trailing_time(runs):
    ds, (sql, pandas), (plain_sql, _) = runs
    first = ds.equipment[0]["equipment_id"]
    lo, hi = _windows(ds)[(first, WIDE_DECLARED)]
    narrow_lo, narrow_hi = _windows(ds)[(first, "outdoor_air_intake_temperature")]
    assert sql[(first, WIDE_DECLARED)]["covered_hours"] == pytest.approx((hi - lo) / 3_600_000.0)
    extra = (SWEEP_LEAD_S + SWEEP_TAIL_S) / 3600.0
    sql_delta = sql[(first, WIDE_DECLARED)]["fault_hours"] - plain_sql[(first, WIDE_DECLARED)]["fault_hours"]
    pandas_delta = pandas[first]["pandas_sensor_fault_hours"][WIDE_DECLARED] - plain_sql[(first, WIDE_DECLARED)]["fault_hours"]
    # each extra edge adds its length less the 30 min threshold, plus any gap that was already below it
    for delta in (sql_delta, pandas_delta):
        assert extra - 2 * STALE_AFTER_H - 1e-6 <= delta <= extra + 1e-6, delta
    assert sql_delta == pytest.approx(pandas_delta, abs=POLICY.sensor_abs_tol_h)


def test_published_datasets_declare_nothing():
    pub = published_hashes()
    for key in ("basic/0/2/3", "edge/0/2/3"):
        profile, seed, equips, days = key.split("/")
        ds = generate(int(seed), int(equips), int(days), profile)
        assert ds.sweep_series == [] and ds.content_hash() == pub[key]
