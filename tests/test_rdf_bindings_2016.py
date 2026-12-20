"""Gate 0 RDF bindings contract and pilot ingest (#2016)."""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from open_fdd.binding.turtle import read_turtle
from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rdf_bindings import ingest as ing
from open_fdd.rdf_bindings import reason_codes as rc

pytest.importorskip("shifty")


def test_gate0_schema_matches_portable_ddl():
    schema = ing.load_gate0_schema()
    ddl = ing.PORTABLE_DDL.read_text(encoding="utf-8")
    for table, meta in schema["tables"].items():
        assert table in ddl, table
        for col in meta["columns"]:
            assert re.search(rf"\b{re.escape(col)}\b", ddl), (table, col)


def test_pilot_manifest_loads():
    manifest = ing.load_pilot_manifest()
    assert manifest.shape_pack_version.startswith("5.2.0")
    assert len(manifest.computations) == 5
    ids = {c.computation_id for c in manifest.computations}
    assert ids == {"FC1", "FC3", "VAV-1", "CHW-1", "economizer_metrics"}


def test_pilot_ingest_fc1_parity_with_spike(tmp_path):
    model = read_turtle(sm.spike_data_paths()[0])
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    try:
        shy_table = "ofdd:Fc1Shape"
        required = list(
            next(r for r in __import__("open_fdd.binding.model", fromlist=["load_catalog"]).load_catalog()["rules"] if r["id"] == "FC1").get("required_roles") or []
        )
        ts_map = sm.point_timeseries_map(tmp_path / "pilot_model.ttl")
        shifty = sm.bindings_from_shape_table(shy_conn, shy_table, required, ts_map=ts_map)
        catalog = sm.catalog_rule_bindings(model, "FC1")
        cat_by_iri = {sm.equip_focus_iri(e): {r: catalog[e].get(r) for r in required} for e in catalog}
        sm.assert_binding_matrix("FC1", cat_by_iri, shifty, required_roles=required)

        full = sm.equip_focus_iri("ahu-fc1-full")
        for role in required:
            shy_ts = (shifty.get(full) or {}).get(role)
            rows = [r for r in tables.point_bindings if r["equipment_uri"] == full and r["role"] == role and r["computation_id"] == "FC1"]
            assert len(rows) == 1
            assert rows[0]["external_ref_id"] == shy_ts
        status = next(r for r in tables.validation_status if r["equipment_uri"] == full and r["computation_id"] == "FC1")
        assert status["conforms"] is True
        assert status["assessment_status"] == rc.ASSESSMENT_ELIGIBLE
    finally:
        shy_conn.close()


def test_chw1_plant_shape_binds(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    status = next(r for r in tables.validation_status if r["equipment_uri"] == chiller and r["computation_id"] == "CHW-1")
    assert status["conforms"] is True
    roles = {
        row["role"]: row["external_ref_id"]
        for row in tables.point_bindings
        if row["equipment_uri"] == chiller and row["computation_id"] == "CHW-1"
    }
    assert roles["supply_chilled_water_temperature"] == "ts-chw-supply"
    assert roles["return_chilled_water_temperature"] == "ts-chw-return"


def test_topology_feeds_edge_materialized(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    upstream = sm.equip_focus_iri("ahu-fc3-full")
    downstream = sm.equip_focus_iri("vav-1")
    edges = [
        e
        for e in tables.topology_edges
        if e["upstream_uri"] == upstream and e["downstream_uri"] == downstream
    ]
    assert len(edges) == 1
    assert edges[0]["relation"] == "feeds"
    assert edges[0]["hop_source"] == "brick_feeds"


def test_dup_oat_ambiguous_reason_code(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    focus = sm.equip_focus_iri("ahu-fc3-dup-oat")
    status = next(r for r in tables.validation_status if r["equipment_uri"] == focus and r["computation_id"] == "FC3")
    assert status["conforms"] is False
    assert status["reason_code"] == rc.AMBIGUOUS_ROLE_BINDING


def test_economizer_metrics_requires_damper_on_full_ahu(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    focus = sm.equip_focus_iri("ahu-fc3-full")
    status = next(
        r for r in tables.validation_status if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics"
    )
    assert status["conforms"] is True
    damper = next(
        r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics" and r["role"] == "outdoor_air_intake_damper_position_command"
    )
    assert damper["external_ref_id"] == "ts-damper-econ"


def test_duckdb_tables_round_trip(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    con = duckdb.connect()
    ing.write_tables_to_duckdb(con, tables)
    n_equip = con.execute("SELECT COUNT(*) FROM fdd.rdf_equipment").fetchone()[0]
    n_val = con.execute("SELECT COUNT(*) FROM fdd.rdf_validation_status").fetchone()[0]
    assert n_equip > 0
    assert n_val >= 5
    con.close()


def test_duckdb_fc1_from_ingest_bindings(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    eligible = ing.eligible_bindings_for_rule(tables, "FC1")
    series = sm.spike_fc1_point_series(fault=True)
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    rows = [(r["equipment_uri"], r["role"], r["external_ref_id"]) for r in eligible if r["is_required"] or r["role"] in sm.FC1_HISTORY_ROLES]
    sm.duckdb_load_history_from_bindings(con, rows, series)
    hours = sm.duckdb_fc1_fault_hours(con)
    full = sm.equip_focus_iri("ahu-fc1-full")
    assert hours[full] is not None and hours[full] > 0
    con.close()
