"""Track B: repeated-run FP stability and canonical SQL alignment (#1835)."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"


def test_max_numeric_delta_rejects_nan_vs_finite():
    from open_fdd.runtime.datafusion.determinism import max_numeric_delta

    a = [{"equipment_id": "AHU-1", "avg_zone_temp": float("nan")}]
    b = [{"equipment_id": "AHU-1", "avg_zone_temp": 22.0}]
    d, col = max_numeric_delta(a, b)
    assert d == float("inf")
    assert col == "avg_zone_temp"


def test_per_column_tolerance_masks_no_smaller_out_of_band_field():
    from open_fdd.runtime.datafusion.determinism import max_numeric_delta_by_column, _tolerance_violations

    # In-band metric drift on avg_zone_temp; out-of-band fault_hours drift must still fail.
    row_a = {"equipment_id": "E1", "avg_zone_temp": 20.0, "fault_hours": 1.0}
    row_b = {"equipment_id": "E1", "avg_zone_temp": 20.0 + 1e-15, "fault_hours": 1.0 + 1e-3}
    per_col = max_numeric_delta_by_column([row_a], [row_b])
    violations = _tolerance_violations(per_col)
    assert any("fault_hours" in v for v in violations)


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
    assert not rep.execution_errors
    for entry in rep.max_deltas:
        assert entry.max_abs_delta <= METRIC_FP_REPEAT_ABS_TOL, entry
        assert not entry.tolerance_violations, entry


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


def test_missing_rule_key_fails_negative_control():
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.determinism import repeated_run_report

    ds = generate(0, 2, 1, "basic")

    class DropsRule:
        def __init__(self):
            self.stats = {}

        def load_dataset(self, _ds):
            pass

        def run_fdd(self, rule_ids):
            return {r: [] for r in rule_ids if r != "FC1"}

        def close(self):
            pass

    rep = repeated_run_report(ds, ["FC1"], repeats=3, runtime_factory=DropsRule)
    assert not rep.ok
    assert any("absent from run" in m for m in rep.identity_mismatches)


def test_runtime_execution_error_fails_negative_control():
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.determinism import repeated_run_report

    ds = generate(0, 2, 1, "basic")

    class ErrorRuntime:
        def __init__(self):
            self.stats = {}

        def load_dataset(self, _ds):
            pass

        def run_fdd(self, rule_ids):
            self.stats = {"errors": {"datafusion FC1": "boom"}}
            return {r: [] for r in rule_ids}

        def close(self):
            pass

    rep = repeated_run_report(ds, ["FC1"], repeats=2, runtime_factory=ErrorRuntime)
    assert not rep.ok
    assert rep.execution_errors


def test_legitimate_empty_list_stable():
    from open_fdd.parity import generate
    from open_fdd.runtime.datafusion.determinism import repeated_run_report

    ds = generate(0, 2, 1, "basic")

    class EmptyStable:
        def __init__(self):
            self.stats = {}

        def load_dataset(self, _ds):
            pass

        def run_fdd(self, rule_ids):
            return {r: [] for r in rule_ids}

        def close(self):
            pass

    rep = repeated_run_report(ds, ["FC1"], repeats=4, runtime_factory=EmptyStable)
    assert rep.ok
    assert rep.max_deltas == [] or all(d.max_abs_delta == 0.0 for d in rep.max_deltas)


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
