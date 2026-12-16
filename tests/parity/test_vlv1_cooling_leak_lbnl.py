"""VLV-1 mat_leak_delta study on LBNL data (#2003).

Shipped default stays 1.11 K; lowering ``mat_leak_delta`` toward the leak signal on ``coi_leakage_050``
can credit VLV-1 but also false-attributes ``oa_bias_4`` (MAT/SAT separation from mixing, not a leak).

Tests skip when the LBNL SDAHU cache is missing (``open-fdd-ml download``).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from open_fdd.ml import lbnl, lbnl_control as ctl
from open_fdd.parity.pandas_ref import pandas_rule_result

RULE = "VLV-1"
FILES = ("AHU_annual.csv", "coi_leakage_050_annual.csv", "oa_bias_4_annual.csv")
OLD_MAT = 1.111111
TUNE_LOW = 0.6


def _cache() -> Path:
    cache = lbnl.default_cache_dir()
    missing = [n for n in FILES if not (cache / n).is_file()]
    if missing:
        pytest.skip(f"LBNL cache missing {missing[0]}; run open-fdd-ml download")
    return cache


def _hours(mat_delta: float, name: str) -> float:
    cache = _cache()
    frame = lbnl.load_sdahu_csv(cache / name, profile="rules")
    frame.attrs["equipment_id"] = "AHU-1"
    h, status, res = pandas_rule_result(RULE, frame, None, 300.0, {"mat_leak_delta": mat_delta})
    if name != "AHU_annual.csv":
        assert status == "FAULT" and res.confirmed_fault is not None
    return float(h or 0.0)


def _leak_credited(mat_delta: float) -> bool:
    cache = _cache()
    runs, on = {}, {}
    params = {"mat_leak_delta": mat_delta}
    for name in ("AHU_annual.csv", "coi_leakage_050_annual.csv"):
        frame = lbnl.load_sdahu_csv(cache / name, profile="rules")
        frame.attrs["equipment_id"] = "AHU-1"
        _, status, res = pandas_rule_result(RULE, frame, None, 300.0, params)
        mask = (
            res.confirmed_fault.reindex(frame.index).fillna(False)
            if status == "FAULT" and res.confirmed_fault is not None
            else pd.Series(False, index=frame.index)
        )
        runs[name] = {RULE: mask}
        on[name] = ctl.running(frame)
    res = ctl.analyze(
        runs,
        on,
        {"coi_leakage_050_annual.csv": "Cooling valve leaking"},
        {"Cooling valve leaking": ((RULE,), "")},
    )
    row = next(r for r in res["files"][0]["rules"] if r["rule"] == RULE)
    return bool(row["credited"])


def _false_attrib_vs_control(mat_delta: float, fault_file: str) -> bool:
    """≥24 h more than control on common run hours with a ≥1 h attributable run (not an expected rule for OAT bias)."""
    cache = _cache()
    step_h = 5 / 60
    min_samples = max(1, int(round(1.0 / step_h)))
    masks = {}
    on = {}
    for name in ("AHU_annual.csv", fault_file):
        frame = lbnl.load_sdahu_csv(cache / name, profile="rules")
        frame.attrs["equipment_id"] = "AHU-1"
        _, status, res = pandas_rule_result(RULE, frame, None, 300.0, {"mat_leak_delta": mat_delta})
        masks[name] = (
            res.confirmed_fault.reindex(frame.index).fillna(False)
            if status == "FAULT" and res.confirmed_fault is not None
            else pd.Series(False, index=frame.index)
        )
        on[name] = ctl.running(frame)
    idx = on["AHU_annual.csv"].index.intersection(on[fault_file].index)
    common = ctl._bool(on[fault_file], idx) & ctl._bool(on["AHU_annual.csv"], idx)
    f = ctl._bool(masks[fault_file], idx) & common
    b = ctl._bool(masks["AHU_annual.csv"], idx) & common
    attr = f & ~b
    delta = ctl.hours(f, step_h) - ctl.hours(b, step_h)
    return bool(delta >= 24 and ctl.run_starts(attr, min_samples))


def test_shipped_default_does_not_credit_leak_on_lbnl():
    assert _hours(OLD_MAT, "AHU_annual.csv") == 0.0
    assert not _leak_credited(OLD_MAT)


def test_site_tuning_can_credit_leak_but_oat_bias_false_attrib():
    assert _leak_credited(TUNE_LOW)
    assert not _false_attrib_vs_control(OLD_MAT, "oa_bias_4_annual.csv")
    assert _false_attrib_vs_control(TUNE_LOW, "oa_bias_4_annual.csv")
