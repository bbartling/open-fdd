"""AVG-ZONE-TEMP: DataFusion FP aggregates are deterministic on synthetic fixtures (#5.1.3 Track A)."""
from __future__ import annotations

import math

import pytest

RULE = "AVG-ZONE-TEMP"
COLS = ("avg_zone_temp", "min_zone_temp", "max_zone_temp")
# Documented notebook / qualification band (open_fdd.notebook.metric_twins.METRIC_FP_TOL).
REL, ABS_TOL = 1e-12, 1e-9


def _fp_close(a: float, b: float) -> bool:
    return abs(a - b) <= max(REL * max(abs(a), abs(b)), ABS_TOL)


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
            m = max(m, abs(float(fa) - float(fb)))
    return m


@pytest.fixture(scope="module")
def datafusion():
    pytest.importorskip("datafusion")
    pytest.importorskip("duckdb")


def test_avg_zone_temp_datafusion_matches_duckdb_and_pandas_three_profiles(datafusion):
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


@pytest.mark.parametrize("profile,equips,days", [("edge", 8, 7), ("inject", 8, 7)])
def test_avg_zone_temp_datafusion_run_to_run_stable(profile, equips, days, datafusion):
    from open_fdd.parity import generate
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    ds = generate(0, equips, days, profile)
    runs: list[dict[str, dict]] = []
    for _ in range(25):
        ad = DataFusionAdapter()
        ad.load(ds)
        runs.append(_by_equip(ad.run([RULE])[RULE]))
        ad.close()
    base = runs[0]
    spread = max(_max_delta(base, other) for other in runs[1:])
    assert spread <= ABS_TOL
    assert math.isfinite(spread)
