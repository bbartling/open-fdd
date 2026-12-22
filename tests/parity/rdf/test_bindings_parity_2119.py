"""#2119 checkbox 3: direct relational vs RDF-derived bindings on synthetic fixtures."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.rdf_bindings.bindings_parity import (
    CASE_IDS,
    inventory_json,
    run_all_bindings_parity_cases,
    run_fc1_bindings_parity_case,
)

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("case_id", [c for c in CASE_IDS if c.startswith("BP-0") and "fc1" in c])
def test_fc1_bindings_parity_case(case_id, tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    if case_id in (
        "BP-01-fc1-fault-assessed",
        "BP-02-fc1-measured-zero-healthy",
        "BP-07-fc1-partial-coverage",
    ):
        pytest.importorskip("datafusion")
    summary = run_fc1_bindings_parity_case(case_id, tmp_path)
    assert summary["case_id"] == case_id


def test_fc3_ambiguous_and_sv_pilot_cases(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    pytest.importorskip("datafusion")
    results = run_all_bindings_parity_cases(tmp_path)
    assert results["BP-05-fc3-ambiguous-bindings"]["reason_code"] == "AMBIGUOUS_ROLE_BINDING"
    assert results["BP-08-sv-absent-proof-pilot"]["reason_code"] == "MISSING_RUN_PROOF"
    assert len(results) == len(CASE_IDS)


def test_full_catalog_serial(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    pytest.importorskip("datafusion")
    results = run_all_bindings_parity_cases(tmp_path)
    assert set(results) == set(CASE_IDS)
    assessed = results["BP-01-fc1-fault-assessed"]
    assert assessed["direct_sql_fault_hours"] == pytest.approx(
        assessed["rdf_projection_fault_hours"], abs=0.05
    )


def test_inventory_json_loads():
    doc = json.loads(inventory_json())
    assert doc["case_ids"] == list(CASE_IDS)
    assert len(doc["expected"]) == len(CASE_IDS)


def test_bindings_parity_cli_inventory(capsys):
    proc = subprocess.run(
        [sys.executable, "-m", "open_fdd.rdf_bindings.bindings_parity_cli", "--inventory"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["ok"] is True
    assert doc["case_count"] == len(CASE_IDS)

