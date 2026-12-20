"""Cross-PR Gate 0.2: Shifty-shaped DuckDB tables feed #2141 analytics (#2138 contract)."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import duckdb
import pytest

from open_fdd.analytics.sql_anomaly import create_core, load_core
from open_fdd.gate0_rdf import CONTRACT_VERSION, apply_portable_ddl, load_gate0_schema, portable_ddl_text
from open_fdd.gate0_rdf.duckdb_insert import insert_rows
from open_fdd.rdf_analytics.pilot_sql import execute_sql, render_economizer_design_context

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "gate02_shifty_pilot_snapshot.json"
ROOT = Path(__file__).resolve().parents[2]
T0 = 1_700_000_000_000
STEP = 300_000


def test_gate0_schema_is_canonical_v2():
    schema = load_gate0_schema()
    assert schema["contract_version"] == CONTRACT_VERSION
    vpk = schema["tables"]["fdd.rdf_validation_status"]["primary_key"]
    assert vpk == ["site_id", "equipment_uri", "computation_id", "subject_id"]
    bpk = schema["tables"]["fdd.rdf_point_bindings"]["primary_key"]
    assert "subject_id" in bpk
    assert "fdd.binding_subject_map" in schema["tables"]


def test_portable_ddl_matches_2138_bindings_branch():
    ref = subprocess.check_output(
        [
            "git",
            "show",
            "origin/cursor/rdf-bindings-2016-7598:open_fdd/rdf_bindings/contract/rdf_tables_portable.sql",
        ],
        cwd=ROOT,
        text=True,
    )
    assert portable_ddl_text().replace("\r\n", "\n") == ref.replace("\r\n", "\n")


def test_portable_schema_json_matches_2138_bindings_branch():
    ref = subprocess.check_output(
        [
            "git",
            "show",
            "origin/cursor/rdf-bindings-2016-7598:open_fdd/rdf_bindings/contract/gate0_schema.json",
        ],
        cwd=ROOT,
        text=True,
    )
    ours = (ROOT / "open_fdd/gate0_rdf/contract/gate0_schema.json").read_text(encoding="utf-8")
    assert json.loads(ours) == json.loads(ref)


def _load_snapshot() -> dict:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert doc["contract_version"] == CONTRACT_VERSION
    return doc


def _materialize_shifty_like_duckdb(conn, snap: dict) -> tuple[str, str, str]:
    create_core(conn, "duckdb")
    apply_portable_ddl(conn, engine="duckdb")
    site = snap["site_id"]
    equip = snap["equipment"]
    insert_rows(conn, "fdd.rdf_equipment", [equip])
    insert_rows(conn, "fdd.rdf_point_bindings", snap["economizer_bindings"])
    if snap.get("sv_range_bindings"):
        insert_rows(conn, "fdd.rdf_point_bindings", snap["sv_range_bindings"])
    if snap.get("subject_map"):
        insert_rows(conn, "fdd.binding_subject_map", snap["subject_map"])
    if snap.get("design_params"):
        insert_rows(conn, "fdd.rdf_design_params", snap["design_params"])
    val = dict(snap["validation_economizer"])
    val["computation_id"] = "ECONOMIZER-METRICS"
    insert_rows(conn, "fdd.rdf_validation_status", [val])

    eq_id = equip["equipment_id"]
    eq_uri = equip["equipment_uri"]
    assert eq_uri
    points = []
    samples = []
    fan_key = None
    for row in snap["economizer_bindings"]:
        ext = row.get("external_ref_id")
        if not ext:
            continue
        point_key = ext
        for sm in snap.get("subject_map") or []:
            if sm["external_ref_id"] == ext:
                point_key = sm.get("point_key") or ext
                break
        role = row["role"]
        if role == "supply_fan_command":
            fan_key = ext
            samples.extend((site, point_key, T0 + i * STEP, v) for i, v in enumerate([0, 1, 1, 0, 1]))
        hist_role = "fan" if role == "supply_fan_command" else role
        points.append({"site_id": site, "point_key": point_key, "equipment_id": eq_id, "role": hist_role})
    assert fan_key is not None
    load_core(conn, "duckdb", points, samples)
    return site, eq_id, fan_key


def test_shifty_snapshot_feeds_economizer_pilot():
    duckdb = pytest.importorskip("duckdb")
    snap = _load_snapshot()
    conn = duckdb.connect(":memory:")
    try:
        site, eq_id, fan_key = _materialize_shifty_like_duckdb(conn, snap)
        roles = [(eq_id, "fan", fan_key)]
        rows = execute_sql(conn, "duckdb", render_economizer_design_context("duckdb", roles, site_id=site))
        assert len(rows) == 1
        assert rows[0]["equipment_id"] == eq_id
        if snap["validation_economizer"]["conforms"]:
            assert rows[0]["assessment_status"] == "ELIGIBLE"
        else:
            assert rows[0]["assessment_status"] == "NOT_ASSESSED"
            assert rows[0]["reason_code"]
        assert math.isclose(float(rows[0]["fan_on_h"]), 2 * STEP / 3_600_000.0, rel_tol=0, abs_tol=1e-9)
    finally:
        conn.close()


def test_sv_range_bindings_use_distinct_subject_ids():
    snap = _load_snapshot()
    subjects = {r["subject_id"] for r in snap["sv_range_bindings"]}
    assert len(subjects) >= 2
    assert "" not in subjects
    map_ids = {r["subject_id"] for r in snap.get("subject_map") or []}
    assert subjects <= map_ids


def test_live_shifty_ingest_feeds_analytics_when_bindings_present(tmp_path):
    ingest = pytest.importorskip(
        "open_fdd.rdf_bindings.ingest",
        reason="live Shifty ingest requires #2138 open_fdd.rdf_bindings on PYTHONPATH",
    )
    pytest.importorskip("shifty")
    tables, _, shy = ingest.run_pilot_ingest(tmp_path)
    shy.close()
    schema = load_gate0_schema()
    assert schema["contract_version"] == CONTRACT_VERSION
    assert tables.point_bindings
    assert tables.subject_map or any(r["subject_id"] for r in tables.point_bindings)