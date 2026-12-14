"""VLV-1 default vs LBNL cooling-valve leak (#2003).

The SDAHU ``coi_leakage_*`` files model a 10-50 % leak with the valve command at zero. The MAT-SAT
separation is often under 1 K, so the old 2 °F (1.11 K) ``mat_leak_delta`` default missed long
attributable runs; 0.5 K catches the leak with no false alarms on the fault-free year.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from open_fdd.ml import lbnl, lbnl_control as ctl
from open_fdd.parity.pandas_ref import pandas_rule_result

RULE = "VLV-1"
FILES = ("AHU_annual.csv", "coi_leakage_050_annual.csv")
OLD_MAT = 1.111111
NEW_MAT = 0.5


def _cache() -> Path:
    cache = lbnl.default_cache_dir()
    missing = [n for n in FILES if not (cache / n).is_file()]
    if missing:
        pytest.skip(f"LBNL cache missing {missing[0]}; run open-fdd-ml download")
    return cache


def _hours(mat_delta: float) -> dict[str, float]:
    cache = _cache()
    out = {}
    for name in FILES:
        frame = lbnl.load_sdahu_csv(cache / name, profile="rules")
        frame.attrs["equipment_id"] = "AHU-1"
        h, status, res = pandas_rule_result(
            RULE, frame, None, 300.0, {"mat_leak_delta": mat_delta},
        )
        out[name] = float(h or 0.0)
        if name != FILES[0]:
            assert status == "FAULT" and res.confirmed_fault is not None
    return out


def _credited(mat_delta: float) -> bool:
    cache = _cache()
    runs, on = {}, {}
    params = {"mat_leak_delta": mat_delta}
    for name in FILES:
        frame = lbnl.load_sdahu_csv(cache / name, profile="rules")
        frame.attrs["equipment_id"] = "AHU-1"
        _, status, res = pandas_rule_result(RULE, frame, None, 300.0, params)
        mask = (
            res.confirmed_fault.reindex(frame.index).fillna(False)
            if status == "FAULT" and res.confirmed_fault is not None
            else __import__("pandas").Series(False, index=frame.index)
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


def test_lbnl_leak_mat_default_credits_expected_rule():
    old = _hours(OLD_MAT)
    new = _hours(NEW_MAT)
    assert old["AHU_annual.csv"] == 0.0
    assert new["AHU_annual.csv"] == 0.0
    assert new["coi_leakage_050_annual.csv"] - new["AHU_annual.csv"] > old["coi_leakage_050_annual.csv"] - old["AHU_annual.csv"]
    assert not _credited(OLD_MAT)
    assert _credited(NEW_MAT)