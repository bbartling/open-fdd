"""Cross-PR Gate 0.2: Shifty-shaped DuckDB tables feed #2141 analytics (#2138 contract)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import duckdb
import pytest

from open_fdd.gate0_rdf import CONTRACT_VERSION, apply_portable_ddl, load_gate0_schema, portable_ddl_text
from open_fdd.rdf_analytics.pilot_sql import execute_sql, render_economizer_design_context
from open_fdd.rdf_analytics.pilot_sql import gate0_economizer_computation_id
from tests.rdf_analytics.gate0_shifty_bridge import (
    add_site2_shared_uri,
    enrich_snapshot_with_mapped_fan_key,
    fan_on_h_from_samples,
    fan_role_tuple,
    materialize_gate02_duckdb,
    seed_fan_history,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "gate02_shifty_pilot_snapshot.json"
DIGEST = Path(__file__).resolve().parent / "fixtures" / "gate0_2138_contract_digest.json"
CONTRACT_DIR = Path(__file__).resolve().parents[2] / "open_fdd" / "gate0_rdf" / "contract"


def test_gate0_schema_is_canonical_v2():
    schema = load_gate0_schema()
    assert schema["contract_version"] == CONTRACT_VERSION
    vpk = schema["tables"]["fdd.rdf_validation_status"]["primary_key"]
    assert vpk == ["site_id", "equipment_uri", "computation_id", "subject_id"]
    bpk = schema["tables"]["fdd.rdf_point_bindings"]["primary_key"]
    assert "subject_id" in bpk
    assert "fdd.binding_subject_map" in schema["tables"]


def test_vendored_gate0_contract_matches_2138_digest():
    pins = json.loads(DIGEST.read_text(encoding="utf-8"))
    assert pins["contract_version"] == CONTRACT_VERSION
    for name, expected in pins["sha256"].items():
        body = (CONTRACT_DIR / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        digest = hashlib.sha256(body.encode()).hexdigest()
        assert digest == expected, name


def test_portable_ddl_declares_every_gate0_table_column():
    schema = load_gate0_schema()
    ddl = portable_ddl_text()
    for table, meta in schema["tables"].items():
        assert table in ddl, table
        for col in meta["columns"]:
            assert re.search(rf"\b{re.escape(col)}\b", ddl), (table, col)


def _load_snapshot() -> dict:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert doc["contract_version"] == CONTRACT_VERSION
    return doc


def _run_economizer(
    conn,
    *,
    site_id: str,
    equipment_id: str,
    fan_point_key: str,
) -> list[dict]:
    roles = [(equipment_id, "fan", fan_point_key)]
    sql = render_economizer_design_context("duckdb", roles, site_id=site_id)
    return execute_sql(conn, "duckdb", sql)


def test_economizer_render_defaults_to_gate0_producer_computation_id():
    assert gate0_economizer_computation_id() == "economizer_metrics"
    snap = _load_snapshot()
    assert snap["validation_economizer"]["computation_id"] == gate0_economizer_computation_id()


def test_shifty_snapshot_feeds_economizer_with_mapped_point_key_and_site_isolation():
    pytest.importorskip("duckdb")
    snap = enrich_snapshot_with_mapped_fan_key(_load_snapshot())
    site2, eq2 = add_site2_shared_uri(snap)
    site1 = snap["site_id"]
    eq1 = snap["equipment"]["equipment_id"]
    _, _, fan_pk, fan_ext = fan_role_tuple(snap, site_id=site1, equipment_id=eq1)
    assert fan_pk != fan_ext, "integration must exercise binding_subject_map point_key != external_ref_id"

    conn = duckdb.connect(":memory:")
    try:
        materialize_gate02_duckdb(conn, snap)
        seed_fan_history(conn, site_id=site1, point_key=fan_pk, equipment_id=eq1)

        rows1 = _run_economizer(conn, site_id=site1, equipment_id=eq1, fan_point_key=fan_pk)
        assert len(rows1) == 1
        assert rows1[0]["equipment_id"] == eq1
        assert rows1[0]["assessment_status"] == "ELIGIBLE"
        assert rows1[0]["reason_code"] in (None, "")
        assert float(rows1[0]["fan_on_h"]) == pytest.approx(fan_on_h_from_samples())

        wrong_roles = [(eq1, "fan", fan_ext)]
        sql_wrong = render_economizer_design_context("duckdb", wrong_roles, site_id=site1)
        bad = execute_sql(conn, "duckdb", sql_wrong)
        assert bad == []

        seed_fan_history(conn, site_id=site2, point_key=fan_pk, equipment_id=eq2)
        rows2 = _run_economizer(conn, site_id=site2, equipment_id=eq2, fan_point_key=fan_pk)
        assert len(rows2) == 1
        assert rows2[0]["equipment_id"] == eq2
        assert rows2[0]["assessment_status"] == "NOT_ASSESSED"
        assert rows2[0]["reason_code"] == "MISSING_REQUIRED_ROLE"
        assert float(rows2[0]["fan_on_h"]) == pytest.approx(fan_on_h_from_samples())
        assert eq2 != eq1
    finally:
        conn.close()


def test_sv_range_bindings_use_distinct_subject_ids():
    snap = _load_snapshot()
    subjects = {r["subject_id"] for r in snap["sv_range_bindings"]}
    assert len(subjects) >= 2
    assert "" not in subjects
    map_ids = {r["subject_id"] for r in snap.get("subject_map") or []}
    assert subjects <= map_ids


def test_live_shifty_ingest_runs_economizer_analytic(tmp_path):
    ingest_mod = pytest.importorskip(
        "open_fdd.rdf_bindings.ingest",
        reason="live ingest needs #2138 open_fdd.rdf_bindings",
    )
    pytest.importorskip("shifty")
    from open_fdd.analytics.sql_anomaly import create_core

    tables, _, shy = ingest_mod.run_pilot_ingest(tmp_path)
    shy.close()
    assert load_gate0_schema()["contract_version"] == CONTRACT_VERSION

    site = "urn:ofdd-spike:site1"
    target_uri = "urn:ofdd-spike:ahu-fc3-full"
    equip_rows = [e for e in tables.equipment if e["site_id"] == site and e["equipment_uri"] == target_uri]
    assert equip_rows
    eq_id = next(e["equipment_id"] for e in equip_rows if e["equipment_uri"] == target_uri)
    fan_row = next(
        b
        for b in tables.point_bindings
        if b["site_id"] == site
        and b["equipment_uri"] == target_uri
        and b["computation_id"] == gate0_economizer_computation_id()
        and b["role"] == "supply_fan_command"
        and b.get("external_ref_id")
    )
    ext = fan_row["external_ref_id"]
    fan_pk = ext
    for sm in tables.subject_map:
        if sm["site_id"] == site and sm["external_ref_id"] == ext and sm.get("point_key"):
            fan_pk = sm["point_key"]
            break

    conn = duckdb.connect(":memory:")
    try:
        create_core(conn, "duckdb")
        ingest_mod.write_tables_to_duckdb(conn, tables)
        seed_fan_history(conn, site_id=site, point_key=fan_pk, equipment_id=eq_id)
        rows = _run_economizer(conn, site_id=site, equipment_id=eq_id, fan_point_key=fan_pk)
        assert len(rows) == 1
        assert rows[0]["equipment_id"] == eq_id
        val = next(
            v
            for v in tables.validation_status
            if v["site_id"] == site
            and v["equipment_uri"] == target_uri
            and v["computation_id"] == gate0_economizer_computation_id()
        )
        if val["conforms"]:
            assert rows[0]["assessment_status"] == "ELIGIBLE"
        else:
            assert rows[0]["assessment_status"] == "NOT_ASSESSED"
        assert float(rows[0]["fan_on_h"]) == pytest.approx(fan_on_h_from_samples())
    finally:
        conn.close()
