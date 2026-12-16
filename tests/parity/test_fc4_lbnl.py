"""#1907 LBNL SDAHU evidence for FC4 GL36 operating-state alignment.

Needs the cached annual CSVs (``open_fdd.ml.lbnl.download`` or ``OPENFDD_ML_CACHE``). Skips cleanly when absent.
"""
from __future__ import annotations

import pytest

pytest.importorskip("pandas")
import pandas as pd

from open_fdd.ml import lbnl, lbnl_control as ctl, lbnl_parity  # noqa: E402
from open_fdd.ml.baseline import run_rule_pack  # noqa: E402

STEP_H = 5 / 60
RULE = "FC4"

PRIMARY = {
    "AHU_annual.csv": "fault_free",
    "damper_stuck_075_annual.csv": "damper",
    "coi_stuck_050_annual.csv": "cooling",
}
OTHER_FAULTS = [f.name for f in lbnl.SDAHU_SUBSET if f.fault != "none" and f.name not in PRIMARY]


def _cache_paths(names: list[str]):
    cache = lbnl.default_cache_dir()
    paths = {name: cache / name for name in names}
    missing = [name for name in names if not paths[name].is_file()]
    return paths, missing


def _load_pack(paths: dict):
    runs = {}
    for name, path in paths.items():
        frame = lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(path, profile="rules"))
        runs[name] = run_rule_pack(frame, poll_seconds=300.0, rules=[RULE]).flags
    return runs


@pytest.fixture(scope="module")
def lbnl_runs():
    paths, missing = _cache_paths(list(PRIMARY))
    if missing:
        pytest.skip(
            "LBNL SDAHU cache missing "
            f"({len(missing)} of {len(paths)} files; set OPENFDD_ML_CACHE or run open_fdd.ml.lbnl.download): "
            + ", ".join(missing)
        )
    return _load_pack(paths)


@pytest.fixture(scope="module")
def lbnl_other_runs(lbnl_runs):
    paths, missing = _cache_paths([n for n in OTHER_FAULTS if n not in PRIMARY])
    if missing:
        return lbnl_runs
    extra = _load_pack(paths)
    return {**lbnl_runs, **extra}


def _fault_hours(flags: dict) -> float:
    m = flags.get(RULE)
    return ctl.hours(m, STEP_H) if m is not None else 0.0


def test_sql_parity_on_primary_slice():
    paths, missing = _cache_paths(list(PRIMARY))
    if missing:
        pytest.skip("LBNL cache not present")
    frames = {
        name: lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(paths[name], profile="rules")).iloc[:576]
        for name in PRIMARY
    }
    rep = lbnl_parity.sql_vs_pandas(frames, rules=[RULE], step_seconds=300)
    assert rep["unexpected"] == [], rep


def test_fault_free_fc4_stays_low(lbnl_runs):
    h = _fault_hours(lbnl_runs["AHU_annual.csv"])
    assert h < 200.0, f"FC4 false alarm on fault-free year: {h:.1f} h"


def test_other_faults_do_not_false_attribute_fc4(lbnl_other_runs):
    """No faulted file ≥24 h above control on common run hours with a ≥1 h attributable run (#1907)."""
    cache = lbnl.default_cache_dir()
    min_samples = max(1, int(round(1.0 / STEP_H)))
    path_ff = cache / lbnl.FAULT_FREE
    frame_ff = lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(path_ff, profile="rules"))
    on_ff = ctl.running(frame_ff)
    base_flags = lbnl_other_runs[lbnl.FAULT_FREE]
    for name, flags in lbnl_other_runs.items():
        if name == lbnl.FAULT_FREE:
            continue
        path = cache / name
        frame = lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(path, profile="rules"))
        on_f = ctl.running(frame)
        idx = on_ff.index.intersection(on_f.index)
        common = ctl._bool(on_f, idx) & ctl._bool(on_ff, idx)
        base_mask = base_flags.get(RULE)
        fault_mask = flags.get(RULE)
        b = (
            ctl._bool(base_mask, idx) & common
            if base_mask is not None
            else pd.Series(False, index=idx)
        )
        f = (
            ctl._bool(fault_mask, idx) & common
            if fault_mask is not None
            else pd.Series(False, index=idx)
        )
        attr = f & ~b
        delta = ctl.hours(f, STEP_H) - ctl.hours(b, STEP_H)
        if delta >= 24 and ctl.run_starts(attr, min_samples):
            pytest.fail(f"{name}: FC4 false attribution Δ={delta:.1f} h with ≥1 h run")


@pytest.fixture(scope="module")
def lbnl_all_runs(lbnl_other_runs):
    return lbnl_other_runs


def test_lbnl_evidence_table_for_pr(lbnl_all_runs):
    base = _fault_hours(lbnl_all_runs[lbnl.FAULT_FREE])
    rows = [
        "\n| File | FC4 fault h (branch) | Δh vs fault-free |",
        "| --- | ---: | ---: |",
    ]
    for lf in lbnl.SDAHU_SUBSET:
        h = _fault_hours(lbnl_all_runs[lf.name])
        rows.append(f"| `{lf.name}` | {h:.1f} | {h - base:.1f} |")
    print("\n".join(rows))
