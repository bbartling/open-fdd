"""#2119 checkbox 3: direct relational vs RDF-derived bindings on synthetic fixtures."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from dataclasses import replace

from open_fdd.rdf_bindings.bindings_parity import (
    SPIKE_SITE_ID,
    BindingIdentityRow,
    CASE_IDS,
    assert_assessed_fc1_projection_bindings,
    inventory_json,
    run_all_bindings_parity_cases,
    run_fc1_bindings_parity_case,
    _direct_fc1_bindings,
)
from open_fdd.binding.model import load_catalog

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


def test_direct_fc1_bindings_without_read_turtle(monkeypatch):
    def forbid(*_args, **_kwargs):
        raise AssertionError("read_turtle must not run for independent direct bindings")

    monkeypatch.setattr("open_fdd.binding.turtle.read_turtle", forbid)
    rows = _direct_fc1_bindings("BP-01-fc1-fault-assessed", "ahu-fc1-full")
    assert len(rows) == 3
    assert all(ext for _eq, _role, ext in rows)


def test_assessed_fc1_rejects_corrupted_projection_bindings(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    from open_fdd.ontology_audit import shape_maps as sm

    equip_local = "ahu-fc1-full"
    equipment_uri = sm.equip_focus_iri(equip_local)
    bindings = _direct_fc1_bindings("BP-01-fc1-fault-assessed", equip_local)
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    series = sm.spike_fc1_point_series(fault=True)
    summary = run_fc1_bindings_parity_case("BP-01-fc1-fault-assessed", tmp_path)
    assert summary["direct_sql_fault_hours"] is not None

    from open_fdd.rdf_bindings.bindings_parity import _case_workdir, _fc1_rdf_projection_outcome

    work = _case_workdir(tmp_path, "corrupt-proj")
    rdf_out = _fc1_rdf_projection_outcome(
        work, series, equipment_uri=equipment_uri, site_id=SPIKE_SITE_ID
    )
    corrupted = tuple(
        replace(row, target_si_unit="invalid") if row.role == "discharge_air_static_pressure"
        else replace(row, subject_id="other") if row.role == "supply_fan_speed_command"
        else row
        for row in rdf_out.bindings
    )
    with pytest.raises(AssertionError, match=r"invalid|other|wrong-site|missing|duplicate|extra"):
        assert_assessed_fc1_projection_bindings(
            site_id=SPIKE_SITE_ID,
            equipment_uri=equipment_uri,
            direct_bindings=bindings,
            projection_rows=corrupted,
            required_roles=required,
        )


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
