"""#1907 LBNL SDAHU evidence for FC4 GL36 operating-state alignment.

Needs the cached annual CSVs (``open_fdd.ml.lbnl.download`` or ``OPENFDD_ML_CACHE``). Skips cleanly when absent.
"""
from __future__ import annotations

import pytest

pytest.importorskip("pandas")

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


def test_other_faults_do_not_dominate_fc4(lbnl_other_runs):
    base = _fault_hours(lbnl_other_runs["AHU_annual.csv"])
    paths, missing = _cache_paths(["AHU_annual.csv"])
    if missing:
        pytest.skip("LBNL cache not present")
    on = ctl.running(lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(paths["AHU_annual.csv"], profile="rules")))
    run_h = ctl.hours(on, STEP_H)
    for name, flags in lbnl_other_runs.items():
        if name == "AHU_annual.csv":
            continue
        delta = _fault_hours(flags) - base
        share = delta / run_h if run_h else 0.0
        assert share < 0.5, f"{name}: FC4 delta share {share:.2%} looks like false attribution"


def test_lbnl_evidence_table_for_pr(lbnl_runs):
    base = _fault_hours(lbnl_runs["AHU_annual.csv"])
    rows = ["\n| File | FC4 fault h | Δh vs fault-free |", "| --- | ---: | ---: |"]
    for name in sorted(lbnl_runs):
        h = _fault_hours(lbnl_runs[name])
        rows.append(f"| `{name}` | {h:.1f} | {h - base:.1f} |")
    print("\n".join(rows))