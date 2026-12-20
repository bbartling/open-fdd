"""Boundary manifest and NF removal gate (#2073)."""
from __future__ import annotations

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


def test_host_artifact_contract_loads():
    doc = load_host_artifact_contract()
    assert doc["host_artifact_contract_version"] == "1.1.0"
    assert "artifact_kinds" in doc
    assert "sql_pack_postgres" in doc["artifact_kinds"]
    assert "timescale_host_boundary" in doc
    assert "building_model_authority" in doc
    assert len(doc["nf_removal_compatibility_gate"]["record_tested_shas_on"]) >= 2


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


def test_check_minimal_core_boundary_script():
    proc = subprocess.run(
        [sys.executable, "scripts/check_minimal_core_boundary.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
