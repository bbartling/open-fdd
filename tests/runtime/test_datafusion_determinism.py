"""Track B: repeated-run FP stability and canonical SQL alignment (#1835)."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"


def test_repeated_runs_zero_drift_on_synthetic_basic():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.contract import METRIC_FP_REPEAT_ABS_TOL
    from open_fdd.runtime.datafusion.determinism import (
        DEFAULT_REPEAT_RULE_IDS,
        repeated_run_report,
    )
    from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime

    ds = generate(0, 8, 7, "basic")
    rep = repeated_run_report(
        ds,
        DEFAULT_REPEAT_RULE_IDS,
        repeats=5,
        runtime_factory=lambda: DataFusionFddRuntime(pack_path=PACK),
    )
    assert rep.ok, rep.to_dict()
    for entry in rep.max_deltas:
        assert entry.max_abs_delta <= METRIC_FP_REPEAT_ABS_TOL, entry


def test_avg_zone_temp_repeat_smoke():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.contract import METRIC_FP_REPEAT_ABS_TOL
    from open_fdd.runtime.datafusion.determinism import repeated_run_report
    from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime

    ds = generate(1, 4, 7, "basic")
    rep = repeated_run_report(
        ds,
        ["AVG-ZONE-TEMP"],
        repeats=7,
        runtime_factory=lambda: DataFusionFddRuntime(pack_path=PACK),
    )
    assert not rep.identity_mismatches, rep.identity_mismatches
    assert rep.ok
    assert rep.max_deltas[0].max_abs_delta <= METRIC_FP_REPEAT_ABS_TOL


def test_runtime_matches_parity_adapter_on_pilot():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter
    from open_fdd.runtime.datafusion import PILOT_RULE_IDS, DataFusionFddRuntime

    ds = generate(0, 2, 3, "basic")
    ad = DataFusionAdapter(pack_path=PACK)
    ad.load(ds)
    try:
        ad_rows = ad.run(PILOT_RULE_IDS)
    finally:
        ad.close()
    rt = DataFusionFddRuntime(pack_path=PACK)
    try:
        rt.load_dataset(ds)
        rt_rows = rt.run_fdd(PILOT_RULE_IDS)
    finally:
        rt.close()
    for rid in PILOT_RULE_IDS:
        key = lambda r: (r.get("equipment_id"), r.get("series_id"), r.get("sensor_role"))
        assert sorted(ad_rows[rid], key=key) == sorted(rt_rows[rid], key=key), rid
