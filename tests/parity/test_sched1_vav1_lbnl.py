"""LBNL SDAHU does not map zone roles: SCHED-1 and VAV-1 are not scored on the AHU annual profile."""
from __future__ import annotations

import pytest

pytest.importorskip("pandas")

from open_fdd.ml import lbnl, lbnl_parity  # noqa: E402
from open_fdd.ml.baseline import run_rule_pack  # noqa: E402


@pytest.fixture(scope="module")
def fault_free_frame():
    path = lbnl.default_cache_dir() / lbnl.FAULT_FREE
    if not path.is_file():
        pytest.skip("LBNL cache missing; run open-fdd-ml download")
    return lbnl_parity.with_run_proof(lbnl.load_sdahu_csv(path, profile="rules"))


def test_lbnl_rules_profile_has_no_zone_temperature(fault_free_frame):
    assert "zone_air_temperature" not in fault_free_frame.columns
    assert "occupancy_status" in fault_free_frame.columns


def test_sched1_and_vav1_are_not_run_on_lbnl_ahu(fault_free_frame):
    flags = run_rule_pack(fault_free_frame, poll_seconds=300.0, rules=["SCHED-1", "VAV-1"]).flags
    assert flags.get("SCHED-1") is None
    assert flags.get("VAV-1") is None
