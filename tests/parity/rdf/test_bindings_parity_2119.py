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

    monkeypatch.setattr("open_fdd.rdf_bindings.bindings_parity.read_turtle", forbid)
    rows = _direct_fc1_bindings("BP-01-fc1-fault-assessed", "ahu-fc1-full")
    assert len(rows) == 3
    assert all(ext for _eq, _role, ext in rows)


def _bp01_projection_fixture(tmp_path):
    from open_fdd.ontology_audit import shape_maps as sm

    from open_fdd.rdf_bindings.bindings_parity import _case_workdir, _fc1_rdf_projection_outcome

    equip_local = "ahu-fc1-full"
    equipment_uri = sm.equip_focus_iri(equip_local)
    bindings = _direct_fc1_bindings("BP-01-fc1-fault-assessed", equip_local)
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    series = sm.spike_fc1_point_series(fault=True)
    work = _case_workdir(tmp_path, "corrupt-proj")
    rdf_out = _fc1_rdf_projection_outcome(
        work, series, equipment_uri=equipment_uri, site_id=SPIKE_SITE_ID
    )
    return bindings, equipment_uri, required, rdf_out


def _assert_projection_identity_rejected(
    *,
    bindings,
    equipment_uri: str,
    required,
    target_rows: tuple,
    site_inventory: tuple,
    match: str,
) -> None:
    with pytest.raises(AssertionError, match=match):
        assert_assessed_fc1_projection_bindings(
            site_id=SPIKE_SITE_ID,
            equipment_uri=equipment_uri,
            direct_bindings=bindings,
            projection_rows=target_rows,
            required_roles=required,
            full_site_fc1_inventory=site_inventory,
        )


@pytest.mark.parametrize(
    ("role", "field", "bad_value", "match"),
    [
        ("discharge_air_static_pressure", "target_si_unit", "invalid", r"invalid"),
        ("supply_fan_speed_command", "subject_id", "other", r"other"),
    ],
)
def test_assessed_fc1_rejects_corrupted_projection_bindings(
    tmp_path, role, field, bad_value, match
):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    bindings, equipment_uri, required, rdf_out = _bp01_projection_fixture(tmp_path)

    def corrupt(row: BindingIdentityRow) -> BindingIdentityRow:
        if row.role != role:
            return row
        return replace(row, **{field: bad_value})

    target_rows = tuple(corrupt(r) for r in rdf_out.bindings)
    site_inventory = tuple(
        corrupt(r) if r.equipment_uri == equipment_uri else r for r in rdf_out.site_fc1_inventory
    )
    _assert_projection_identity_rejected(
        bindings=bindings,
        equipment_uri=equipment_uri,
        required=required,
        target_rows=target_rows,
        site_inventory=site_inventory,
        match=match,
    )


def test_assessed_fc1_rejects_foreign_site_inventory_row(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    bindings, equipment_uri, required, rdf_out = _bp01_projection_fixture(tmp_path)
    site_inventory = rdf_out.site_fc1_inventory + (
        BindingIdentityRow(
            site_id="foreign-site",
            equipment_uri=equipment_uri,
            computation_id="FC1",
            role="discharge_air_static_pressure",
            subject_id="subj:evil",
            external_ref_id="ts-dsp-full",
            target_si_unit="PA",
        ),
    )
    _assert_projection_identity_rejected(
        bindings=bindings,
        equipment_uri=equipment_uri,
        required=required,
        target_rows=rdf_out.bindings,
        site_inventory=site_inventory,
        match=r"foreign-site",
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
