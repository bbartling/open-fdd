"""AVG-ZONE-TEMP: DataFusion FP aggregates and notebook comparator (#5.1.3 Track A)."""
from __future__ import annotations

import math

import pytest

RULE = "AVG-ZONE-TEMP"
COLS = ("avg_zone_temp", "min_zone_temp", "max_zone_temp")
ABS_TOL = 1e-9
KEYS = COLS


def _by_equip(rows: list[dict]) -> dict[str, dict]:
    return {str(r["equipment_id"]): r for r in rows if r.get("equipment_id") is not None}


def _max_delta(a: dict[str, dict], b: dict[str, dict]) -> float:
    m = 0.0
    for eid in sorted(set(a) | set(b)):
        ra, rb = a.get(eid, {}), b.get(eid, {})
        for c in COLS:
            fa, fb = ra.get(c), rb.get(c)
            if fa is None and fb is None:
                continue
            assert fa is not None and fb is not None, (eid, c, fa, fb)
            d = abs(float(fa) - float(fb))
            assert math.isfinite(d), (eid, c, fa, fb)
            m = max(m, d)
    return m


def test_compare_metric_rows_enforces_zone_fp_band():
    from open_fdd.notebook.metric_twins import compare_metric_rows, metric_fp_band

    pan = {"E1": {"avg_zone_temp": 20.0, "min_zone_temp": 20.0, "max_zone_temp": 20.0}}
    sql_out = [{"equipment_id": "E1", "avg_zone_temp": 20.001, "min_zone_temp": 20.0, "max_zone_temp": 20.0}]
    ok, why = compare_metric_rows(sql_out, pan, metric_keys=KEYS)
    assert not ok and "avg_zone_temp" in why

    ulp = 20.0 + metric_fp_band(20.0, 20.0, rel=1e-12, abs_tol=ABS_TOL) * 0.5
    sql_in = [{"equipment_id": "E1", "avg_zone_temp": ulp, "min_zone_temp": 20.0, "max_zone_temp": 20.0}]
    ok, why = compare_metric_rows(sql_in, pan, metric_keys=KEYS)
    assert ok, why

    for bad in (float("inf"), float("nan")):
        sql_bad = [{"equipment_id": "E1", "avg_zone_temp": bad, "min_zone_temp": 20.0, "max_zone_temp": 20.0}]
        ok, why = compare_metric_rows(sql_bad, pan, metric_keys=KEYS)
        assert not ok and "non-finite" in why, (bad, why)


@pytest.fixture(scope="module")
def datafusion():
    pytest.importorskip("datafusion")
    pytest.importorskip("duckdb")


def test_avg_zone_temp_datafusion_matches_duckdb_and_pandas_three_profiles(datafusion):
    from open_fdd.notebook.metric_twins import compare_metric_rows
    from open_fdd.parity import compare, generate, reference
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter
    from open_fdd.parity.policy import Policy

    policy = Policy(require_all_twins=True)
    for profile, equips, days in (("basic", 8, 7), ("edge", 8, 7), ("inject", 4, 2)):
        ds = generate(0, equips, days, profile)
        ref = reference(ds, rules=[RULE])
        duck = DuckDBAdapter()
        duck.load(ds)
        duck_rows = duck.run([RULE])[RULE]
        duck.close()
        df = DataFusionAdapter()
        df.load(ds)
        df_rows = df.run([RULE])[RULE]
        df.close()

        assert compare({RULE: duck_rows}, ref, policy).ok
        assert compare({RULE: df_rows}, ref, policy).ok
        assert _by_equip(duck_rows).keys() == _by_equip(df_rows).keys()
        assert _max_delta(_by_equip(duck_rows), _by_equip(df_rows)) <= ABS_TOL

        pan = {
            eid: {
                "avg_zone_temp": item.get("pandas"),
                "min_zone_temp": item.get("min_zone_temp"),
                "max_zone_temp": item.get("max_zone_temp"),
            }
            for eid, item in ref[RULE].items()
        }
        ok, note = compare_metric_rows(duck_rows, pan, metric_keys=KEYS)
        assert ok, note
        ok, note = compare_metric_rows(df_rows, pan, metric_keys=KEYS)
        assert ok, note


@pytest.mark.parametrize("profile,equips,days", [("edge", 8, 7), ("inject", 8, 7)])
def test_avg_zone_temp_datafusion_run_to_run_stable(profile, equips, days, datafusion):
    from open_fdd.parity import generate
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    ds = generate(0, equips, days, profile)
    expected = {str(e["equipment_id"]) for e in ds.equipment}
    runs: list[dict[str, dict]] = []
    for _ in range(25):
        ad = DataFusionAdapter()
        ad.load(ds)
        raw = ad.run([RULE])[RULE]
        assert ad.stats.get("errors") == {}, ad.stats.get("errors")
        mapped = _by_equip(raw)
        assert set(mapped) == expected, (set(mapped) ^ expected)
        assert any(r.get("avg_zone_temp") is not None for r in mapped.values()), (
            "no assessed zone temperatures"
        )
        runs.append(mapped)
        ad.close()
    base = runs[0]
    spread = max(_max_delta(base, other) for other in runs[1:])
    assert spread <= ABS_TOL
    assert math.isfinite(spread)
