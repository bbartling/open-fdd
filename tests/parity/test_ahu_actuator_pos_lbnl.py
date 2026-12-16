"""#2002 LBNL SDAHU evidence for AHU actuator command vs feedback rules.

Needs the cached annual CSVs (``open_fdd.ml.lbnl.download`` or ``OPENFDD_ML_CACHE``). Skips cleanly when absent.
"""
from __future__ import annotations

import pytest

pytest.importorskip("pandas")

from open_fdd.ml import lbnl, lbnl_control as ctl, lbnl_parity  # noqa: E402
from open_fdd.ml.baseline import run_rule_pack  # noqa: E402

STEP_H = 5 / 60
RULE_OA = "AHU-OA-DMP-POS"
RULE_CLG = "AHU-CLG-VLV-POS"
RULE_HTG = "AHU-HTG-VLV-POS"
TARGETS = {RULE_OA, RULE_CLG, RULE_HTG}

PRIMARY = {
    "AHU_annual.csv": "fault_free",
    "damper_stuck_075_annual.csv": RULE_OA,
    "coi_stuck_050_annual.csv": RULE_CLG,
}
OTHER_FAULTS = [f.name for f in lbnl.SDAHU_SUBSET if f.fault != "none" and f.name not in PRIMARY]


def _cache_paths(names: list[str]):
    cache = lbnl.default_cache_dir()
    paths = {name: cache / name for name in names}
    missing = [name for name in names if not paths[name].is_file()]
    return paths, missing


def _load_pack(paths: dict):
    on, runs = {}, {}
    for name, path in paths.items():
        frame = lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(path, profile="rules"))
        on[name] = ctl.running(frame)
        runs[name] = run_rule_pack(frame, poll_seconds=300.0, rules=list(TARGETS)).flags
    return on, runs


@pytest.fixture(scope="module")
def lbnl_runs():
    paths, missing = _cache_paths(list(PRIMARY))
    if missing:
        pytest.skip(
            "LBNL SDAHU cache missing "
            f"({len(missing)} of {len(paths)} primary files; set OPENFDD_ML_CACHE or run open_fdd.ml.lbnl.download): "
            + ", ".join(missing)
        )
    return _load_pack(paths)


@pytest.fixture(scope="module")
def lbnl_other_runs(lbnl_runs):
    paths, missing = _cache_paths([n for n in OTHER_FAULTS if n not in PRIMARY])
    if missing:
        return lbnl_runs[0], lbnl_runs[1]
    extra = _load_pack(paths)
    on = {**lbnl_runs[0], **extra[0]}
    runs = {**lbnl_runs[1], **extra[1]}
    return on, runs


def _fault_hours(flags: dict, rule: str) -> float:
    m = flags.get(rule)
    return ctl.hours(m, STEP_H) if m is not None else 0.0


def test_sql_parity_on_primary_files():
    """SQL == pandas on a short LBNL slice (full-year SQL parity is covered by the inject harness)."""
    paths, missing = _cache_paths(list(PRIMARY))
    if missing:
        pytest.skip("LBNL cache not present")
    frames = {}
    for name in PRIMARY:
        full = lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(paths[name], profile="rules"))
        frames[name] = full.iloc[:576]  # 2 days at 5 min
    for rule in TARGETS:
        rep = lbnl_parity.sql_vs_pandas(frames, rules=[rule], step_seconds=300)
        assert rep["unexpected"] == [], rep


def test_fault_free_control_low_on_actuator_rules(lbnl_runs):
    runs = lbnl_runs[1]
    base = runs[lbnl.FAULT_FREE]
    for rule in TARGETS:
        h = _fault_hours(base, rule)
        assert h < 100.0, f"{rule} false alarm on fault-free year: {h:.1f} h"


def test_damper_stuck_credits_oa_rule(lbnl_runs):
    runs = lbnl_runs[1]
    name = "damper_stuck_075_annual.csv"
    base = runs[lbnl.FAULT_FREE]
    faulted = runs[name]
    delta = _fault_hours(faulted, RULE_OA) - _fault_hours(base, RULE_OA)
    assert delta > 1000.0, f"expected strong credit on {RULE_OA}, delta_h={delta:.1f}"


def test_cooling_stuck_credits_clg_rule(lbnl_runs):
    runs = lbnl_runs[1]
    name = "coi_stuck_050_annual.csv"
    base = runs[lbnl.FAULT_FREE]
    faulted = runs[name]
    delta = _fault_hours(faulted, RULE_CLG) - _fault_hours(base, RULE_CLG)
    assert delta > 1000.0, f"expected strong credit on {RULE_CLG}, delta_h={delta:.1f}"


def test_other_lbnl_faults_do_not_dominate_actuator_rules(lbnl_other_runs):
    on, runs = lbnl_other_runs
    base = runs[lbnl.FAULT_FREE]
    run_h = ctl.hours(on[lbnl.FAULT_FREE], STEP_H)
    for name in OTHER_FAULTS:
        if name not in runs:
            continue
        faulted = runs[name]
        for rule in TARGETS:
            delta = _fault_hours(faulted, rule) - _fault_hours(base, rule)
            share = delta / run_h if run_h else 0.0
            assert share < 0.5, f"{name}: {rule} delta share {share:.2%} looks like false attribution"


def test_lbnl_evidence_table_for_pr(lbnl_runs):
    on, runs = lbnl_runs
    base_h = {rule: _fault_hours(runs[lbnl.FAULT_FREE], rule) for rule in TARGETS}
    rows = [
        "\n| File | Rule | Fault h | Δh vs fault-free | Credited | TTD h |",
        "| --- | --- | ---: | ---: | --- | ---: |",
    ]
    onset = ctl.effective_onset(on[lbnl.FAULT_FREE])
    for name in ("AHU_annual.csv", "damper_stuck_075_annual.csv", "coi_stuck_050_annual.csv"):
        for rule in TARGETS:
            h = _fault_hours(runs[name], rule)
            delta = h - base_h[rule]
            credited = False
            ttd = None
            if name == "damper_stuck_075_annual.csv" and rule == RULE_OA and delta > 1000:
                credited = True
                starts = ctl.run_starts(runs[name].get(rule, False), min_samples=3)
                if starts and onset is not None:
                    ttd = (starts[0] - onset).total_seconds() / 3600.0
            if name == "coi_stuck_050_annual.csv" and rule == RULE_CLG and delta > 1000:
                credited = True
                starts = ctl.run_starts(runs[name].get(rule, False), min_samples=3)
                if starts and onset is not None:
                    ttd = (starts[0] - onset).total_seconds() / 3600.0
            ttd_s = f"{ttd:.1f}" if ttd is not None else "—"
            rows.append(
                f"| {name} | {rule} | {h:.1f} | {delta:.1f} | {'yes' if credited else 'no'} | {ttd_s} |"
            )
    print("\n".join(rows))
    assert rows
