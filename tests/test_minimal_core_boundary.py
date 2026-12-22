"""Boundary manifest and NF removal gate (#2073)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.migration.nf_host import (
    load_host_artifact_contract,
    nf_removal_is_blocked,
    nf_removal_is_blocked_for_status,
)

ROOT = Path(__file__).resolve().parents[1]


def _boundary_module():
    path = ROOT / "scripts" / "check_minimal_core_boundary.py"
    spec = importlib.util.spec_from_file_location("check_minimal_core_boundary", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_host_artifact_contract_loads():
    doc = load_host_artifact_contract()
    assert doc["host_artifact_contract_version"] == "1.1.0"
    assert "artifact_kinds" in doc
    assert "sql_pack_postgres" in doc["artifact_kinds"]
    assert "timescale_host_boundary" in doc
    assert "building_model_authority" in doc
    record_on = doc["nf_removal_compatibility_gate"]["record_tested_shas_on"]
    assert any("/issues/2073" in u for u in record_on)
    assert any("/issues/2119" in u for u in record_on)


def test_nf_removal_gate_blocked():
    assert nf_removal_is_blocked() is True
    gate = load_host_artifact_contract()["nf_removal_compatibility_gate"]
    assert gate["status"] == "blocked"
    assert gate["tested_core_sha"] is None
    assert len(gate["required_runtime_proofs"]) >= 4


@pytest.mark.parametrize(
    "status,blocked",
    [
        ("blocked", True),
        ("open", False),
        ("OPEN", False),
        ("", True),
        (None, True),
        ("unknown", True),
        (123, True),
    ],
)
def test_nf_removal_is_blocked_fail_closed(status, blocked):
    assert nf_removal_is_blocked_for_status(status) is blocked


def test_boundary_workflow_runs_without_path_filter():
    text = (ROOT / ".github/workflows/minimal-core-boundary.yml").read_text(encoding="utf-8")
    assert "paths:" not in text


def test_boundary_manifest_references_contract():
    boundary = json.loads((ROOT / "plans/minimal-core-boundary.json").read_text(encoding="utf-8"))
    rel = boundary["nf_host_transitional"]["removal_gate_contract_path"]
    assert (ROOT / rel).is_file()


def test_open_gate_passes_check_without_nf_host_files():
    mcb = _boundary_module()
    boundary = json.loads((ROOT / "plans" / "minimal-core-boundary.json").read_text(encoding="utf-8"))
    contract = json.loads(json.dumps(load_host_artifact_contract()))
    gate = dict(contract["nf_removal_compatibility_gate"])
    gate["status"] = "open"
    gate["tested_core_sha"] = "4bd45161f4a5a5ab164e7f5bd141f39c19a7f872"
    gate["tested_plugin_sha"] = "935be5c6be0d6ab06a364cd3c502edb1600c7a8e"
    contract["nf_removal_compatibility_gate"] = gate
    boundary["nf_host_transitional"]["required_files"] = ["__nf_host_removed_after_cutover__"]
    problems = mcb.check(boundary, contract)
    assert not any("nf_host file missing" in p for p in problems)
    assert not any("timescale host boundary DDL" in p for p in problems)
    assert problems == []


def test_gate_open_requires_both_shas():
    mcb = _boundary_module()
    valid_core = "4bd45161f4a5a5ab164e7f5bd141f39c19a7f872"
    valid_plugin = "935be5c6be0d6ab06a364cd3c502edb1600c7a8e"
    gate = {
        "status": "open",
        "tested_core_sha": valid_core,
        "tested_plugin_sha": None,
        "record_tested_shas_on": [],
    }
    assert mcb._check_gate_state(gate)
    gate["tested_plugin_sha"] = valid_plugin
    assert not mcb._check_gate_state(gate)
    assert mcb._nf_host_paths_required(gate) is False


@pytest.mark.parametrize(
    "core_sha,plugin_sha,expect_gate_errors",
    [
        (
            "4bd45161f4a5a5ab164e7f5bd141f39c19a7f872",
            "935be5c6be0d6ab06a364cd3c502edb1600c7a8e",
            False,
        ),
        (
            "4BD45161F4A5A5AB164E7F5BD141F39C19A7F872",
            "935be5c6be0d6ab06a364cd3c502edb1600c7a8e",
            False,
        ),
        ("a" * 30, "b" * 40, True),
        ("a" * 40, "b" * 30, True),
        ("pending", "b" * 40, True),
        ("a" * 40, "pending", True),
        ("g" * 40, "b" * 40, True),
        ("", "b" * 40, True),
    ],
)
def test_open_gate_requires_full_40_hex_shas(core_sha, plugin_sha, expect_gate_errors):
    mcb = _boundary_module()
    gate = {
        "status": "open",
        "tested_core_sha": core_sha,
        "tested_plugin_sha": plugin_sha,
    }
    problems = mcb._check_gate_state(gate)
    assert bool(problems) is expect_gate_errors
    if expect_gate_errors:
        assert mcb._nf_host_paths_required(gate) is True
    else:
        assert mcb._nf_host_paths_required(gate) is False


def test_check_fails_when_protected_nf_file_missing():
    mcb = _boundary_module()
    boundary = json.loads((ROOT / "plans" / "minimal-core-boundary.json").read_text(encoding="utf-8"))
    contract = load_host_artifact_contract()
    boundary["nf_host_transitional"]["required_files"] = ["__missing_nf_host_guard_file__"]
    problems = mcb.check(boundary, contract)
    assert any("nf_host file missing" in p for p in problems)


def test_protected_paths_include_timescale_and_hook():
    boundary = json.loads((ROOT / "plans" / "minimal-core-boundary.json").read_text(encoding="utf-8"))
    host_files = boundary["nf_host_transitional"]["required_files"]
    assert "nf-app/timescale/install.sql" in host_files
    assert "scripts/nf/hooks/nf_app_sync.py" in host_files


def test_check_minimal_core_boundary_script():
    proc = subprocess.run(
        [sys.executable, "scripts/check_minimal_core_boundary.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_architecture_scorecard_criterion_13_matches_boundary_gate():
    from open_fdd.architecture.scorecard import evaluate_scorecard, load_manifest

    criteria = {c["id"] for c in load_manifest()["criteria"]}
    assert 13 in criteria
    report = evaluate_scorecard()
    assert report.criteria.get(13) is True, report.summary()
