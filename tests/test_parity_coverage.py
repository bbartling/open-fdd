"""The parity coverage manifest (tests/parity/coverage.json) matches the repo, and the checker catches drift."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_parity_coverage", ROOT / "scripts" / "check_parity_coverage.py")
cpc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cpc)
MANIFEST = json.loads((ROOT / "tests" / "parity" / "coverage.json").read_text(encoding="utf-8"))


def _errors(mutate):
    m = copy.deepcopy(MANIFEST)
    mutate(m)
    return cpc.check(m, ROOT)


def test_manifest_is_current():
    assert cpc.check(MANIFEST, ROOT) == []
    assert len(MANIFEST["rules"]) == 92 and len(MANIFEST["analytics"]) == 22


def test_missing_and_extra_rows_fail():
    assert any("missing row FC1" in e for e in _errors(lambda m: m["rules"].pop("FC1")))
    assert any("extra row NOPE" in e for e in _errors(lambda m: m["analytics"].update(NOPE=m["analytics"]["sensor_stats"])))


def test_null_twin_needs_a_reason_and_matches_no_twin():
    def drop(m):
        m["rules"]["FC1"]["pandas"] = None
    errs = _errors(drop)
    assert any("without an exemption" in e for e in errs) and any("NO_TWIN" in e for e in errs)


def test_missing_test_file_and_lane_drift_fail():
    def bad(m):
        m["analytics"]["zone_comfort"]["test"] = "tests/test_nope.py"
        m["analytics"]["motor_weekly_runtime_skipped"]["postgres_lane"] = True
        m["analytics"]["motor_weekly_runtime_skipped"]["engines"].append("postgres")
    errs = _errors(bad)
    assert any("test_nope.py does not exist" in e for e in errs)
    assert any("not in the postgres pytest line" in e for e in errs)


def test_node_leg_and_known_difference_drift_fail():
    def bad(m):
        m["analytics"]["zone_comfort"]["node_leg"] = "nonsense"
        m["rules"]["FCU-VALVE-PASS-CLG"]["known_difference"] = None
        m["rules"]["FC1"]["known_difference"] = "FC1"
    errs = _errors(bad)
    assert any("not a sql_grid kind" in e for e in errs)
    assert any("FCU-VALVE-PASS-CLG" in e and "does not mark" in e for e in errs)
    assert any("FC1 is not in" in e for e in errs)
