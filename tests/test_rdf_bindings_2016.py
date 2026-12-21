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
from open_fdd.rdf_bindings import sync as rb_sync
from open_fdd.rdf_bindings.rdf_model import S223_NS, equipment_class_from_model

pytest.importorskip("shifty")


def test_gate0_schema_matches_portable_ddl():
    schema = ing.load_gate0_schema()
    ddl = ing.PORTABLE_DDL.read_text(encoding="utf-8")
    assert schema["contract_version"] in ddl
    for table, meta in schema["tables"].items():
        assert table in ddl, table
        for col in meta["columns"]:
            assert re.search(rf"\b{re.escape(col)}\b", ddl), (table, col)


def test_gate0_contract_files_lf_normalized():
    """Windows checkout: .gitattributes enforces LF; tests still normalize when comparing bytes."""
    from open_fdd.rdf_bindings.fixture import gate0_contract_files, gate0_contract_version

    assert gate0_contract_version() == ing.load_gate0_schema()["contract_version"]
    for path in gate0_contract_files().values():
        raw = path.read_bytes()
        assert raw.replace(b"\r\n", b"\n") == raw, path.name
    pilot = Path(__file__).resolve().parents[1] / "open_fdd/rdf_bindings/pilot"
    for rel in ("manifest.json", "model_extension.ttl"):
        raw = (pilot / rel).read_bytes()
        assert raw.replace(b"\r\n", b"\n") == raw, rel


def test_site_scoped_equipment_id_differs_for_same_uri(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    row_a = tables.equipment[0]
    tables_b = rb_sync.snapshot_tables(tables)
    site_b = "urn:ofdd-spike:site-isolated-west"
    rb_sync.rekey_site(tables_b, site_b)
    row_b = next(r for r in tables_b.equipment if r["equipment_uri"] == row_a["equipment_uri"])
    assert row_b["site_id"] == site_b
    assert row_a["equipment_id"].startswith("equip:")
    assert row_b["equipment_id"] != row_a["equipment_id"]


def test_pilot_manifest_loads():
    manifest = ing.load_pilot_manifest()
    assert manifest.shape_pack_version.startswith("5.2.0")
    assert len(manifest.computations) == 6
    ids = {c.computation_id for c in manifest.computations}
    assert ids == {"FC1", "FC3", "VAV-1", "CHW-1", "SV-RANGE", "economizer_metrics"}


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
        status = next(
            r
            for r in tables.validation_status
            if r["equipment_uri"] == full
            and r["computation_id"] == "FC1"
            and r["subject_id"] == ""
        )
        assert status["conforms"] is True
        assert status["assessment_status"] == rc.ASSESSMENT_ELIGIBLE
    finally:
        shy_conn.close()


def test_chw1_plant_shape_binds(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    status = next(
        r
        for r in tables.validation_status
        if r["equipment_uri"] == chiller and r["computation_id"] == "CHW-1" and r["subject_id"] == ""
    )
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
    assert edges[0]["medium"] == "unspecified"


def test_dup_oat_ambiguous_reason_code(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    focus = sm.equip_focus_iri("ahu-fc3-dup-oat")
    status = next(
        r
        for r in tables.validation_status
        if r["equipment_uri"] == focus and r["computation_id"] == "FC3" and r["subject_id"] == ""
    )
    assert status["conforms"] is False
    assert status["reason_code"] == rc.AMBIGUOUS_ROLE_BINDING


_ECONIZER_FIXTURE_AHUS = """
local:ahu-econ-fan-status-only a phIoT:equip ;
    rdfs:label "Economizer fan status only" ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-sf-stat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:fan, phIoT:run, phIoT:discharge, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-fan-status-only ;
    local:ofddRole "supply_fan_operating_status" ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-sf-stat" ] .
local:pt-econ-mat-stat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-fan-status-only ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-stat" ] .
local:pt-econ-rat-stat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-fan-status-only ;
    local:ofddRole "return_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-stat" ] .
local:pt-econ-oat-stat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:outside, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-fan-status-only ;
    local:ofddRole "outdoor_air_intake_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-oat-stat" ] .
local:pt-econ-dpr-stat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-fan-status-only ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-stat" ] .

local:ahu-econ-web-oat-only a phIoT:equip ;
    rdfs:label "Economizer web OAT only" ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-sf-web a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:fan, phIoT:run, phIoT:discharge, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-web-oat-only ;
    local:ofddRole "supply_fan_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-sf-web" ] .
local:pt-econ-wx-oat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phScience:temp, phIoT:weather, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-web-oat-only ;
    local:ofddRole "weather_service_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-wx-oat" ] .
local:pt-econ-mat-web a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-web-oat-only ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-web" ] .
local:pt-econ-rat-web a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-web-oat-only ;
    local:ofddRole "return_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-web" ] .
local:pt-econ-dpr-web a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-web-oat-only ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-web" ] .

local:ahu-econ-missing-fan a phIoT:equip ;
    rdfs:label "Economizer missing fan group" ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-mat-nofan a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-fan ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-nofan" ] .
local:pt-econ-rat-nofan a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-fan ;
    local:ofddRole "return_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-nofan" ] .
local:pt-econ-oat-nofan a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:outside, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-fan ;
    local:ofddRole "outdoor_air_intake_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-oat-nofan" ] .
local:pt-econ-dpr-nofan a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-fan ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-nofan" ] .

local:ahu-econ-missing-oat a phIoT:equip ;
    rdfs:label "Economizer missing oat group" ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-sf-no-oat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:fan, phIoT:run, phIoT:discharge, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-oat ;
    local:ofddRole "supply_fan_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-sf-no-oat" ] .
local:pt-econ-mat-no-oat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-oat ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-no-oat" ] .
local:pt-econ-rat-no-oat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-oat ;
    local:ofddRole "return_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-no-oat" ] .
local:pt-econ-dpr-no-oat a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-missing-oat ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-no-oat" ] .
"""


def _economizer_validation(tables, local_equip_id: str) -> dict:
    focus = sm.equip_focus_iri(local_equip_id)
    return next(
        r
        for r in tables.validation_status
        if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics"
    )


def test_economizer_command_only_fan_passes(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    status = _economizer_validation(tables, "ahu-fc3-full")
    assert status["conforms"] is True
    assert status["reason_code"] is None
    assert json.loads(status["missing_roles"]) == []
    focus = sm.equip_focus_iri("ahu-fc3-full")
    by_role = {
        r["role"]: r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics"
    }
    assert by_role["supply_fan_command"]["point_uri"]
    assert not by_role.get("supply_fan_operating_status", {}).get("point_uri")
    assert by_role["supply_fan_command"]["is_required"] is False


def test_economizer_status_only_fan_passes(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + _ECONIZER_FIXTURE_AHUS)
    status = _economizer_validation(tables, "ahu-econ-fan-status-only")
    assert status["conforms"] is True
    assert json.loads(status["missing_roles"]) == []
    focus = sm.equip_focus_iri("ahu-econ-fan-status-only")
    by_role = {
        r["role"]: r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics"
    }
    assert by_role["supply_fan_operating_status"]["point_uri"]
    assert not by_role.get("supply_fan_command", {}).get("point_uri")


def test_economizer_bas_oat_only_passes(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    status = _economizer_validation(tables, "ahu-fc3-full")
    assert status["conforms"] is True
    focus = sm.equip_focus_iri("ahu-fc3-full")
    by_role = {
        r["role"]: r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics"
    }
    assert by_role["outdoor_air_intake_temperature"]["point_uri"]
    assert not by_role.get("weather_service_air_temperature", {}).get("point_uri")


def test_economizer_web_oat_only_passes(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + _ECONIZER_FIXTURE_AHUS)
    status = _economizer_validation(tables, "ahu-econ-web-oat-only")
    assert status["conforms"] is True
    assert json.loads(status["missing_roles"]) == []
    focus = sm.equip_focus_iri("ahu-econ-web-oat-only")
    by_role = {
        r["role"]: r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus and r["computation_id"] == "economizer_metrics"
    }
    assert by_role["weather_service_air_temperature"]["point_uri"]
    assert not by_role.get("outdoor_air_intake_temperature", {}).get("point_uri")


def test_economizer_missing_fan_group_reported(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + _ECONIZER_FIXTURE_AHUS)
    status = _economizer_validation(tables, "ahu-econ-missing-fan")
    assert status["conforms"] is False
    assert status["reason_code"] == rc.MISSING_REQUIRED_ROLE
    assert json.loads(status["missing_roles"]) == ["fan"]


def test_economizer_missing_oat_group_reported(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + _ECONIZER_FIXTURE_AHUS)
    status = _economizer_validation(tables, "ahu-econ-missing-oat")
    assert status["conforms"] is False
    assert status["reason_code"] == rc.MISSING_REQUIRED_ROLE
    assert json.loads(status["missing_roles"]) == ["oat"]


def test_economizer_role_contract_matches_gate0_schema():
    from open_fdd.rdf_bindings.role_contract import role_contract_for_computation

    contract = role_contract_for_computation("economizer_metrics", catalog_analytics=True)
    assert contract is not None
    assert "return_air_temperature" in contract.required
    fan = next(g for g in contract.any_of if g.group_id == "fan")
    assert set(fan.roles) == {"supply_fan_operating_status", "supply_fan_command"}
    oat = next(g for g in contract.any_of if g.group_id == "oat")
    assert set(oat.roles) == {"outdoor_air_intake_temperature", "weather_service_air_temperature"}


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


def test_synthetic_pilot_has_no_private_identifiers():
    root = Path(__file__).resolve().parents[1] / "open_fdd/rdf_bindings/pilot"
    blob = b"".join(p.read_bytes() for p in root.rglob("*") if p.suffix in {".ttl", ".json"})
    text = blob.decode("utf-8", errors="ignore").lower()
    for banned in ("bbartling", "normal framework", "nf-console", "customer", "acme"):
        assert banned not in text


def test_equipment_and_sensor_identities_distinct(tmp_path):
    tables, model_path, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    bound = [r for r in tables.point_bindings if r["point_uri"]]
    assert bound
    for row in bound:
        assert row["equipment_uri"] != row["point_uri"]
        assert row["external_ref_id"]
        assert row["external_ref_id"] != row["point_uri"]
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    cls = equipment_class_from_model(model_path, chiller)
    assert cls == f"{S223_NS}Chiller"
    equip_row = next(r for r in tables.equipment if r["equipment_uri"] == chiller)
    assert equip_row["equipment_class"] == cls
    assert not rb_sync.validate_binding_units(tables)
    assert not rb_sync.validate_ingest_provenance(tables)
    assert not rb_sync.validate_topology_rows(tables.topology_edges)


def test_unit_metadata_matches_input_contract(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    chw = [
        r
        for r in tables.point_bindings
        if r["computation_id"] == "CHW-1" and r["role"].endswith("water_temperature")
    ]
    assert chw
    for row in chw:
        assert row["target_si_unit"] == "DEG_C"
        if row["role"] == "return_chilled_water_temperature":
            assert row["source_unit_uri"] == "http://qudt.org/vocab/unit/DEG_C"
            assert row["si_scale"] == 1.0
            assert row["si_offset"] == 0.0


def test_atomic_sync_replaces_model_hash(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables_v1, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site = tables_v1.equipment[0]["site_id"]
    snap_v1 = rb_sync.snapshot_tables(tables_v1)
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables_v1, site)
    hash_v1 = con.execute(
        "SELECT DISTINCT model_hash FROM fdd.rdf_equipment WHERE site_id = ?", [site]
    ).fetchall()
    assert len(hash_v1) == 1

    tables_v2, _, shy_conn2 = ing.run_pilot_ingest(tmp_path)
    shy_conn2.close()
    assert tables_v2.model_hash == tables_v1.model_hash
    tables_v2.model_hash = "synthetic-second-sync-hash"
    for row in tables_v2.equipment:
        if row["site_id"] == site:
            row["model_hash"] = tables_v2.model_hash
    for row in tables_v2.validation_status:
        if row["site_id"] == site:
            row["model_hash"] = tables_v2.model_hash
    rb_sync.atomic_sync_site(con, tables_v2, site)
    hashes = {
        r[0]
        for r in con.execute(
            "SELECT DISTINCT model_hash FROM fdd.rdf_validation_status WHERE site_id = ?", [site]
        ).fetchall()
    }
    assert hashes == {"synthetic-second-sync-hash"}
    rb_sync.rollback_site(con, snap_v1, site)
    rolled = con.execute(
        "SELECT DISTINCT model_hash FROM fdd.rdf_validation_status WHERE site_id = ?", [site]
    ).fetchone()[0]
    assert rolled == snap_v1.model_hash
    con.close()


def test_site_isolation_on_atomic_sync(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site_a = tables.equipment[0]["site_id"]
    site_b = "urn:ofdd-spike:site-isolated-west"
    tables_b = rb_sync.snapshot_tables(tables)
    rb_sync.rekey_site(tables_b, site_b)

    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables, site_a)
    rb_sync.atomic_sync_site(con, tables_b, site_b)
    assert rb_sync.count_site_rows(con, site_a)["fdd.rdf_equipment"] > 0
    assert rb_sync.count_site_rows(con, site_b)["fdd.rdf_equipment"] > 0
    rb_sync.atomic_sync_site(con, ing.IngestTables(), site_a)
    assert rb_sync.count_site_rows(con, site_a)["fdd.rdf_equipment"] == 0
    assert rb_sync.count_site_rows(con, site_b)["fdd.rdf_equipment"] > 0
    con.close()


def test_ddl_migration_idempotent(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    db_path = tmp_path / "migrate.duckdb"
    con = duckdb.connect(str(db_path))
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.apply_portable_ddl_migrate(con)
    con.execute("INSERT INTO fdd.rdf_equipment VALUES ('s', 'e', 'e', 'c', NULL, 'h', now())")
    con.close()


_BINDINGS_EXTERNAL_REF_IDX = "rdf_point_bindings_external_ref_idx"


_LEGACY_BINDINGS_DDL = """
CREATE SCHEMA IF NOT EXISTS fdd;
CREATE TABLE IF NOT EXISTS fdd.rdf_point_bindings (
  site_id          TEXT NOT NULL,
  equipment_uri    TEXT NOT NULL,
  computation_id   TEXT NOT NULL,
  role             TEXT NOT NULL,
  subject_id       TEXT NOT NULL DEFAULT '',
  is_required      BOOLEAN NOT NULL,
  point_uri        TEXT,
  external_ref_id  TEXT,
  binding_scope    TEXT NOT NULL,
  source_unit_uri  TEXT,
  target_si_unit   TEXT NOT NULL,
  si_scale         DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  si_offset        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  value_count      INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (site_id, equipment_uri, computation_id, role, subject_id)
);
CREATE INDEX IF NOT EXISTS rdf_point_bindings_external_ref_idx
  ON fdd.rdf_point_bindings (site_id, external_ref_id);
"""


def test_ddl_migration_adds_unit_evidence_valid_and_restores_index(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute(_LEGACY_BINDINGS_DDL)
    con.execute(
        """
        INSERT INTO fdd.rdf_point_bindings (
          site_id, equipment_uri, computation_id, role, subject_id,
          is_required, point_uri, external_ref_id, binding_scope,
          source_unit_uri, target_si_unit, si_scale, si_offset, value_count
        ) VALUES (
          's', 'e', 'FC1', 'discharge_air_temperature', '',
          TRUE, 'urn:p', 'ts-1', 'own',
          'http://qudt.org/vocab/unit/DEG_C', 'DEG_C', 1.0, 0.0, 1
        )
        """
    )
    rb_sync.apply_portable_ddl_migrate(con)
    cols = {r[1] for r in con.execute('PRAGMA table_info("fdd.rdf_point_bindings")').fetchall()}
    assert "unit_evidence_valid" in cols
    assert (
        con.execute(
            "SELECT unit_evidence_valid FROM fdd.rdf_point_bindings WHERE external_ref_id = 'ts-1'"
        ).fetchone()[0]
        is False
    )
    indexes = {
        r[0]
        for r in con.execute(
            "SELECT index_name FROM duckdb_indexes() "
            "WHERE table_name = 'rdf_point_bindings'"
        ).fetchall()
    }
    assert _BINDINGS_EXTERNAL_REF_IDX in indexes
    assert (
        con.execute(
            "SELECT point_uri FROM fdd.rdf_point_bindings "
            "WHERE site_id = 's' AND external_ref_id = 'ts-1'"
        ).fetchone()[0]
        == "urn:p"
    )
    rb_sync.apply_portable_ddl_migrate(con)
    con.close()


def test_ddl_migration_unit_column_rollback_on_failure(tmp_path, monkeypatch):
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute(_LEGACY_BINDINGS_DDL)
    con.execute(ing.PORTABLE_DDL.read_text(encoding="utf-8"))
    real_reapply = ing._reapply_portable_ddl
    state = {"fail": True}

    def flaky_reapply(connection):
        if state["fail"]:
            state["fail"] = False
            raise duckdb.Error("simulated portable ddl failure")
        real_reapply(connection)

    monkeypatch.setattr(ing, "_reapply_portable_ddl", flaky_reapply)
    with pytest.raises(duckdb.Error, match="simulated"):
        ing._migrate_bindings_unit_evidence_column(con)
    cols_after_fail = {
        r[1] for r in con.execute('PRAGMA table_info("fdd.rdf_point_bindings")').fetchall()
    }
    assert "unit_evidence_valid" not in cols_after_fail
    indexes_after_fail = {
        r[0]
        for r in con.execute(
            "SELECT index_name FROM duckdb_indexes() WHERE table_name = 'rdf_point_bindings'"
        ).fetchall()
    }
    assert _BINDINGS_EXTERNAL_REF_IDX in indexes_after_fail
    ing._migrate_bindings_unit_evidence_column(con)
    assert "unit_evidence_valid" in {
        r[1] for r in con.execute('PRAGMA table_info("fdd.rdf_point_bindings")').fetchall()
    }
    con.close()


def test_failed_atomic_sync_rolls_back(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site = tables.equipment[0]["site_id"]
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables, site)
    before = rb_sync.count_site_rows(con, site)
    bad = rb_sync.snapshot_tables(tables)
    for suffix in ("1", "2"):
        bad.equipment.append(
            {
                "site_id": site,
                "equipment_uri": f"urn:ofdd-spike:dup-{suffix}",
                "equipment_id": "duplicate-display-id",
                "equipment_class": f"{S223_NS}Equipment",
                "label": None,
                "model_hash": bad.model_hash,
                "synced_at": bad.synced_at,
            }
        )
    with pytest.raises(duckdb.ConstraintException):
        rb_sync.atomic_sync_site(con, bad, site)
    after = rb_sync.count_site_rows(con, site)
    assert after == before
    con.close()


def test_eligible_bindings_respects_subject_level_validation(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    twin = sm.equip_focus_iri("ahu-sv-twin")
    sv_valid = [
        r
        for r in tables.validation_status
        if r["computation_id"] == "SV-RANGE" and r["equipment_uri"] == twin
    ]
    assert len(sv_valid) == 2
    failed = sv_valid[0]
    failed["conforms"] = False
    failed["assessment_status"] = rc.ASSESSMENT_NOT_ASSESSED
    failed["reason_code"] = rc.MISSING_REQUIRED_ROLE
    eligible = ing.eligible_bindings_for_rule(tables, "SV-RANGE")
    twin_bindings = [r for r in eligible if r["equipment_uri"] == twin]
    assert len(twin_bindings) == 1
    assert twin_bindings[0]["subject_id"] == sv_valid[1]["subject_id"]

    focus = sm.equip_focus_iri("ahu-fc1-full")
    fc1_eligible = ing.eligible_bindings_for_rule(tables, "FC1")
    assert fc1_eligible
    assert all(r["subject_id"] == "" for r in fc1_eligible if r["equipment_uri"] == focus)


def test_gate0_economizer_computation_id_shared_with_analytics():
    assert ing.gate0_computation_id("economizer_metrics") == "economizer_metrics"
    pilot = ing.load_pilot_manifest()
    econ = next(c for c in pilot.computations if c.catalog_analytics)
    assert econ.computation_id == ing.gate0_computation_id("economizer_metrics")


def test_subject_map_resync_preserves_point_key_and_bound_at(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables_v1, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site = tables_v1.equipment[0]["site_id"]
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables_v1, site)
    first_seen = {
        r[0]: r[1]
        for r in con.execute(
            "SELECT subject_id, first_seen_at FROM fdd.binding_subject_map WHERE site_id = ?",
            [site],
        ).fetchall()
    }
    assert first_seen
    expected_keys = {}
    for sid, ext in con.execute(
        "SELECT subject_id, external_ref_id FROM fdd.binding_subject_map WHERE site_id = ?",
        [site],
    ).fetchall():
        pk = f"pk:{ext}"
        expected_keys[sid] = pk
        con.execute(
            "UPDATE fdd.binding_subject_map SET point_key = ?, bound_at = first_seen_at WHERE site_id = ? AND subject_id = ?",
            [pk, site, sid],
        )
    tables_v2, _, shy_conn2 = ing.run_pilot_ingest(tmp_path)
    shy_conn2.close()
    rb_sync.atomic_sync_site(con, tables_v2, site)
    rows = con.execute(
        "SELECT subject_id, point_key, bound_at, first_seen_at FROM fdd.binding_subject_map WHERE site_id = ?",
        [site],
    ).fetchall()
    con.close()
    assert len(rows) == len(expected_keys)
    for sid, pk, bound_at, seen in rows:
        assert pk == expected_keys[sid]
        assert bound_at is not None
        assert seen == first_seen[sid]


def test_rollback_after_forward_merge_clears_resolved_subject_map(tmp_path):
    """Codex probe: rollback must not re-apply forward subject-map merge."""
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site = tables.equipment[0]["site_id"]
    snap = rb_sync.snapshot_tables(tables)
    assert snap.subject_map
    assert all(r["point_key"] is None and r["bound_at"] is None for r in snap.subject_map)
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables, site)
    con.execute(
        "UPDATE fdd.binding_subject_map SET point_key = 'resolved', bound_at = first_seen_at WHERE site_id = ?",
        [site],
    )
    tables_fwd, _, shy_conn2 = ing.run_pilot_ingest(tmp_path)
    shy_conn2.close()
    rb_sync.atomic_sync_site(con, tables_fwd, site)
    resolved_before = con.execute(
        "SELECT COUNT(*) FROM fdd.binding_subject_map WHERE site_id = ? AND point_key IS NOT NULL",
        [site],
    ).fetchone()[0]
    assert resolved_before == len(snap.subject_map)
    rb_sync.rollback_site(con, snap, site)
    resolved_after = con.execute(
        "SELECT COUNT(*) FROM fdd.binding_subject_map WHERE site_id = ? AND point_key IS NOT NULL",
        [site],
    ).fetchone()[0]
    assert resolved_after == 0
    con.close()


def test_rollback_restores_snapshot_row_equality_including_nulls(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site = tables.equipment[0]["site_id"]
    snap = rb_sync.snapshot_tables(tables)
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables, site)
    tables_mut, _, shy_conn2 = ing.run_pilot_ingest(tmp_path)
    shy_conn2.close()
    tables_mut.model_hash = "mutated-after-forward-sync"
    for row in tables_mut.equipment:
        if row["site_id"] == site:
            row["model_hash"] = tables_mut.model_hash
    rb_sync.atomic_sync_site(con, tables_mut, site)
    rb_sync.rollback_site(con, snap, site)
    restored = rb_sync.fetch_site_tables(con, site)
    con.close()

    def _sorted_rows(rows):
        return sorted(rows, key=lambda r: json.dumps(r, sort_keys=True, default=str))

    for table, expected in rb_sync._rows_for_site(snap, site).items():
        assert _sorted_rows(expected) == _sorted_rows(rb_sync._rows_for_site(restored, site)[table])


def test_rollback_site_isolation(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site_a = tables.equipment[0]["site_id"]
    site_b = "urn:ofdd-spike:site-rollback-isolated"
    tables_b = rb_sync.snapshot_tables(tables)
    rb_sync.rekey_site(tables_b, site_b)
    snap_a = rb_sync.snapshot_tables(tables)
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables_b, site_b)
    tables_mut, _, shy2 = ing.run_pilot_ingest(tmp_path)
    shy2.close()
    rb_sync.atomic_sync_site(con, tables_mut, site_a)
    rb_sync.rollback_site(con, snap_a, site_a)
    count_b = rb_sync.count_site_rows(con, site_b)["fdd.rdf_equipment"]
    con.close()
    assert count_b > 0


def test_rollback_failed_transaction_preserves_live_site(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    site = tables.equipment[0]["site_id"]
    con = duckdb.connect()
    rb_sync.apply_portable_ddl_migrate(con)
    rb_sync.atomic_sync_site(con, tables, site)
    con.execute(
        "UPDATE fdd.binding_subject_map SET point_key = 'live-resolved' WHERE site_id = ?",
        [site],
    )
    bad = rb_sync.snapshot_tables(tables)
    bad.equipment.append(dict(bad.equipment[0]))
    with pytest.raises(duckdb.ConstraintException):
        rb_sync.rollback_site(con, bad, site)
    still = con.execute(
        "SELECT COUNT(*) FROM fdd.binding_subject_map WHERE site_id = ? AND point_key = 'live-resolved'",
        [site],
    ).fetchone()[0]
    con.close()
    assert still == len(tables.subject_map)


def test_sv_range_singleton_requires_shape_conformance(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    solo = sm.equip_focus_iri("ahu-sv-solo")
    status = next(
        r
        for r in tables.validation_status
        if r["equipment_uri"] == solo and r["computation_id"] == "SV-RANGE"
    )
    assert status["conforms"] is False
    assert status["reason_code"] == rc.MISSING_RUN_PROOF
    eligible = ing.eligible_bindings_for_rule(tables, "SV-RANGE")
    assert not [r for r in eligible if r["equipment_uri"] == solo]


def test_economizer_excludes_invalid_oat_alternative_when_web_satisfies_group(tmp_path):
    snippet = """
local:ahu-econ-dual-oat a phIoT:equip ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-bas-bad a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:outside, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-oat ;
    local:ofddRole "outdoor_air_intake_temperature" ;
    qudt:hasUnit <http://qudt.org/vocab/unit/NOT_A_REAL_UNIT> ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-bas-bad" ] .
local:pt-econ-wx-good a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phScience:temp, phIoT:weather, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-oat ;
    local:ofddRole "weather_service_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-wx-good" ] .
local:pt-econ-mat-dual a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-oat ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-dual" ] .
local:pt-econ-rat-dual a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-oat ;
    local:ofddRole "return_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-dual" ] .
local:pt-econ-sf-dual a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:fan, phIoT:run, phIoT:discharge, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-oat ;
    local:ofddRole "supply_fan_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-sf-dual" ] .
local:pt-econ-dpr-dual a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-oat ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-dual" ] .
"""
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + snippet)
    focus = sm.equip_focus_iri("ahu-econ-dual-oat")
    status = _economizer_validation(tables, "ahu-econ-dual-oat")
    assert status["conforms"] is True
    eligible = ing.eligible_bindings_for_rule(tables, "economizer_metrics")
    oat_rows = [r for r in eligible if r["equipment_uri"] == focus and r["role"] in (
        "outdoor_air_intake_temperature",
        "weather_service_air_temperature",
    )]
    assert len(oat_rows) == 1
    assert oat_rows[0]["role"] == "weather_service_air_temperature"
    econ_id = ing.gate0_computation_id("economizer_metrics")
    published_oat = [
        r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus
        and r["computation_id"] == econ_id
        and r["role"] in (
            "outdoor_air_intake_temperature",
            "weather_service_air_temperature",
        )
    ]
    assert len(published_oat) == 1
    assert published_oat[0]["role"] == "weather_service_air_temperature"
    assert published_oat[0]["unit_evidence_valid"] is True
    bas_bad = [
        r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus
        and r["computation_id"] == econ_id
        and r["role"] == "outdoor_air_intake_temperature"
    ]
    assert not bas_bad


def test_economizer_required_role_unit_failure_reason_preserved(tmp_path):
    snippet = """
local:ahu-econ-rat-no-unit a phIoT:equip ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-rat-nounit a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-rat-no-unit ;
    local:ofddRole "return_air_temperature" ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-nounit" ] .
local:pt-econ-mat-nu a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-rat-no-unit ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-nu" ] .
local:pt-econ-oat-nu a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:outside, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-rat-no-unit ;
    local:ofddRole "outdoor_air_intake_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-oat-nu" ] .
local:pt-econ-sf-nu a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:fan, phIoT:run, phIoT:discharge, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-rat-no-unit ;
    local:ofddRole "supply_fan_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-sf-nu" ] .
local:pt-econ-dpr-nu a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-rat-no-unit ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-nu" ] .
"""
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + snippet)
    status = _economizer_validation(tables, "ahu-econ-rat-no-unit")
    assert status["conforms"] is False
    assert status["reason_code"] == rc.UNIT_MISSING_OR_INVALID
    assert "return_air_temperature" in json.loads(status["missing_roles"])


def test_sv_range_twin_sensors_share_role_distinct_subject_pk(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    twin = sm.equip_focus_iri("ahu-sv-twin")
    bindings = [
        r
        for r in tables.point_bindings
        if r["computation_id"] == "SV-RANGE"
        and r["equipment_uri"] == twin
        and r["role"] == "discharge_air_temperature"
    ]
    assert len(bindings) == 2
    subjects = {b["subject_id"] for b in bindings}
    assert "" not in subjects
    assert len(subjects) == 2
    assert bindings[0]["external_ref_id"] != bindings[1]["external_ref_id"]
    con = duckdb.connect()
    ing.apply_portable_ddl(con)
    ing.write_tables_to_duckdb(con, tables)
    con.close()

    validations = [
        r
        for r in tables.validation_status
        if r["computation_id"] == "SV-RANGE" and r["equipment_uri"] == twin
    ]
    assert len(validations) == 2
    assert all(v["assessment_status"] == rc.ASSESSMENT_ELIGIBLE for v in validations)


def test_missing_dimensional_unit_rejected():
    from open_fdd.rdf_bindings.units import resolve_unit_for_role

    ev = resolve_unit_for_role(
        "urn:ofdd-spike:pt-chw-supply",
        "supply_chilled_water_temperature",
        target_si_unit="DEG_C",
        unit_by_point={},
    )
    assert not ev.valid
    assert ev.reason_code == rc.UNIT_MISSING_OR_INVALID


def test_native_fahrenheit_and_stored_celsius_same_si(tmp_path):
    from open_fdd.rdf_bindings.units import convert_value_to_si, point_unit_map, resolve_unit_for_role

    tables, model_path, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    units = point_unit_map(model_path)
    supply = sm.equip_focus_iri("chiller-chw1-full")
    supply_uri = next(
        r["point_uri"]
        for r in tables.point_bindings
        if r["equipment_uri"] == supply and r["role"] == "supply_chilled_water_temperature"
    )
    return_uri = next(
        r["point_uri"]
        for r in tables.point_bindings
        if r["equipment_uri"] == supply and r["role"] == "return_chilled_water_temperature"
    )
    ev_f = resolve_unit_for_role(supply_uri, "supply_chilled_water_temperature", target_si_unit="DEG_C", unit_by_point=units)
    ev_c = resolve_unit_for_role(return_uri, "return_chilled_water_temperature", target_si_unit="DEG_C", unit_by_point=units)
    assert ev_f.valid and ev_c.valid
    raw_f = 68.0
    raw_c = 20.0
    assert convert_value_to_si(raw_f, ev_f) == pytest.approx(convert_value_to_si(raw_c, ev_c))


def test_invalid_unit_rejected():
    from open_fdd.rdf_bindings.units import resolve_unit_for_role

    ev = resolve_unit_for_role(
        "urn:ofdd-spike:pt-dat-bad-unit",
        "mixed_air_temperature",
        target_si_unit="DEG_C",
        unit_by_point={
            "urn:ofdd-spike:pt-dat-bad-unit": frozenset(
                {"http://qudt.org/vocab/unit/NOT_A_REAL_UNIT"}
            ),
        },
    )
    assert not ev.valid
    assert ev.reason_code == rc.UNIT_MISSING_OR_INVALID


def test_binding_row_unit_valid_uses_persisted_evidence_flag():
    from open_fdd.rdf_bindings.units import binding_row_unit_valid

    row = {
        "point_uri": "urn:example/status",
        "role": "supply_fan_operating_status",
        "target_si_unit": "NUM",
        "source_unit_uri": None,
        "unit_evidence_valid": False,
    }
    assert binding_row_unit_valid(row) is False


def test_economizer_omits_ambiguous_fan_status_when_command_satisfies_group(tmp_path):
    snippet = """
local:ahu-econ-dual-fan a phIoT:equip ;
    ph:hasTag phIoT:equip, phIoT:ahu ;
    phIoT:siteRef local:site1 .
local:pt-econ-oat-f a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phScience:temp, phIoT:weather, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-fan ;
    local:ofddRole "weather_service_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-oat-f" ] .
local:pt-econ-mat-f a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:mixed, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-fan ;
    local:ofddRole "mixed_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-mat-f" ] .
local:pt-econ-rat-f a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:return, phScience:air, phScience:temp, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-fan ;
    local:ofddRole "return_air_temperature" ;
    qudt:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-rat-f" ] .
local:pt-econ-sf-f a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:fan, phIoT:run, phIoT:discharge, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-fan ;
    local:ofddRole "supply_fan_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-sf-f" ] .
local:pt-econ-st-f a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:sensor, phIoT:fan, phIoT:run, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-fan ;
    local:ofddRole "supply_fan_operating_status" ;
    qudt:hasUnit unit:DEG_C ;
    qudt:hasUnit unit:PA ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-st-f" ] .
local:pt-econ-dpr-f a phIoT:point ;
    ph:hasTag phIoT:point, phIoT:cmd, phIoT:damper, phIoT:outside, phIoT:his, phIoT:cur ;
    phIoT:siteRef local:site1 ;
    phIoT:equipRef local:ahu-econ-dual-fan ;
    local:ofddRole "outdoor_air_intake_damper_position_command" ;
    qudt:hasUnit unit:PERCENT ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-econ-dpr-f" ] .
"""
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    tables = _pilot_ingest_with_model_extension(tmp_path, base + snippet)
    focus = sm.equip_focus_iri("ahu-econ-dual-fan")
    status = _economizer_validation(tables, "ahu-econ-dual-fan")
    assert status["conforms"] is True
    econ_id = ing.gate0_computation_id("economizer_metrics")
    fan_rows = [
        r
        for r in tables.point_bindings
        if r["equipment_uri"] == focus
        and r["computation_id"] == econ_id
        and r["role"] in ("supply_fan_operating_status", "supply_fan_command")
    ]
    assert len(fan_rows) == 1
    assert fan_rows[0]["role"] == "supply_fan_command"
    assert fan_rows[0]["unit_evidence_valid"] is True


def _pilot_ingest_with_model_extension(tmp_path: Path, extension_ttl: str) -> ing.IngestTables:
    manifest = ing.load_pilot_manifest()
    custom_ext = tmp_path / "model_extension.ttl"
    custom_ext.write_text(extension_ttl, encoding="utf-8")
    model_files = [manifest.model_files[0], custom_ext]
    model_merged = ing.merge_turtle(model_files, tmp_path / "pilot_model.ttl")
    shy_db = ing.refresh_shifty_database(model_merged, manifest.shape_files, tmp_path / "shifty.sqlite")
    shy_conn = sqlite3.connect(shy_db)
    try:
        return ing.ingest_from_shifty(shy_conn, manifest=manifest, model_path=model_merged)
    finally:
        shy_conn.close()


def test_chw_missing_supply_unit_rejected_at_ingest(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    no_unit_supply = base.replace("    qudt:hasUnit unit:DEG_F ;\n", "")
    tables = _pilot_ingest_with_model_extension(tmp_path, no_unit_supply)
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    status = next(
        r for r in tables.validation_status if r["equipment_uri"] == chiller and r["computation_id"] == "CHW-1"
    )
    supply = next(
        r
        for r in tables.point_bindings
        if r["equipment_uri"] == chiller
        and r["computation_id"] == "CHW-1"
        and r["role"] == "supply_chilled_water_temperature"
    )
    assert not supply["source_unit_uri"]
    assert status["conforms"] is False
    assert status["reason_code"] == rc.UNIT_MISSING_OR_INVALID
    assert status["assessment_status"] == rc.ASSESSMENT_NOT_ASSESSED
    assert not ing.eligible_bindings_for_rule(tables, "CHW-1")


def test_chw_invalid_supply_unit_blocks_rule_eligibility(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    bad = base.replace(
        "qudt:hasUnit unit:DEG_F ;",
        "qudt:hasUnit <http://qudt.org/vocab/unit/NOT_A_REAL_UNIT> ;",
        1,
    )
    tables = _pilot_ingest_with_model_extension(tmp_path, bad)
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    status = next(
        r for r in tables.validation_status if r["equipment_uri"] == chiller and r["computation_id"] == "CHW-1"
    )
    assert status["conforms"] is False
    assert status["reason_code"] == rc.UNIT_MISSING_OR_INVALID
    assert not ing.eligible_bindings_for_rule(tables, "CHW-1")


def test_chw_conflicting_dual_unit_declarations_block_eligibility(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    deg_f_line = "    qudt:hasUnit unit:DEG_F ;\n"
    for extra in (
        deg_f_line + "    qudt:hasUnit unit:DEG_C ;\n",
        "    qudt:hasUnit unit:DEG_C ;\n" + deg_f_line,
    ):
        tables = _pilot_ingest_with_model_extension(
            tmp_path, base.replace(deg_f_line, extra, 1)
        )
        chiller = sm.equip_focus_iri("chiller-chw1-full")
        status = next(
            r for r in tables.validation_status
            if r["equipment_uri"] == chiller and r["computation_id"] == "CHW-1"
        )
        assert status["conforms"] is False
        assert status["reason_code"] == rc.UNIT_MISSING_OR_INVALID
        assert not ing.eligible_bindings_for_rule(tables, "CHW-1")


def test_chw_repeated_identical_unit_declaration_still_eligible(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    deg_f_line = "    qudt:hasUnit unit:DEG_F ;\n"
    tables = _pilot_ingest_with_model_extension(
        tmp_path, base.replace(deg_f_line, deg_f_line + deg_f_line, 1)
    )
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    status = next(
        r for r in tables.validation_status
        if r["equipment_uri"] == chiller and r["computation_id"] == "CHW-1"
    )
    assert status["conforms"] is True
    assert ing.eligible_bindings_for_rule(tables, "CHW-1")


def test_point_unit_map_survives_shifty_refresh(tmp_path):
    base = (ing.PILOT_DIR / "model_extension.ttl").read_text(encoding="utf-8")
    conflict = base.replace(
        "    qudt:hasUnit unit:DEG_F ;\n",
        "    qudt:hasUnit unit:DEG_F ;\n    qudt:hasUnit unit:DEG_C ;\n",
        1,
    )
    from open_fdd.rdf_bindings.units import point_unit_map

    tables_v1, model_v1, shy1 = _pilot_ingest_with_model_extension_full(tmp_path, conflict)
    shy1.close()
    supply = next(
        r["point_uri"]
        for r in tables_v1.point_bindings
        if r["role"] == "supply_chilled_water_temperature" and r["computation_id"] == "CHW-1"
    )
    units = point_unit_map(model_v1)
    assert len(units[sm.normalize_iri(supply)]) == 2
    tables_v2, model_v2, shy2 = _pilot_ingest_with_model_extension_full(
        tmp_path / "refresh", conflict
    )
    shy2.close()
    units2 = point_unit_map(model_v2)
    assert len(units2[sm.normalize_iri(supply)]) == 2
    status = next(
        r for r in tables_v2.validation_status
        if r["computation_id"] == "CHW-1"
        and r["equipment_uri"] == sm.equip_focus_iri("chiller-chw1-full")
    )
    assert status["conforms"] is False


def _pilot_ingest_with_model_extension_full(tmp_path: Path, extension_ttl: str):
    manifest = ing.load_pilot_manifest()
    custom_ext = tmp_path / "model_extension.ttl"
    custom_ext.parent.mkdir(parents=True, exist_ok=True)
    custom_ext.write_text(extension_ttl, encoding="utf-8")
    model_files = [manifest.model_files[0], custom_ext]
    model_merged = ing.merge_turtle(model_files, tmp_path / "pilot_model.ttl")
    shy_db = ing.refresh_shifty_database(model_merged, manifest.shape_files, tmp_path / "shifty.sqlite")
    shy_conn = sqlite3.connect(shy_db)
    tables = ing.ingest_from_shifty(shy_conn, manifest=manifest, model_path=model_merged)
    return tables, model_merged, shy_conn


def test_chw_supply_fahrenheit_conversion_metadata(tmp_path):
    tables, _, shy_conn = ing.run_pilot_ingest(tmp_path)
    shy_conn.close()
    chiller = sm.equip_focus_iri("chiller-chw1-full")
    row = next(
        r
        for r in tables.point_bindings
        if r["equipment_uri"] == chiller
        and r["role"] == "supply_chilled_water_temperature"
        and r["computation_id"] == "CHW-1"
    )
    assert row["source_unit_uri"] == "http://qudt.org/vocab/unit/DEG_F"
    assert row["target_si_unit"] == "DEG_C"
    assert row["si_scale"] == pytest.approx(5.0 / 9.0)
    assert row["si_offset"] == pytest.approx(-32.0 * 5.0 / 9.0)


def test_analytics_join_against_pilot_bindings(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from open_fdd.rdf_bindings.fixture import publish_pilot_to_duckdb

    con = duckdb.connect()
    tables, site = publish_pilot_to_duckdb(con, tmp_path)
    focus = sm.equip_focus_iri("ahu-fc3-full")
    rows = con.execute(
        """
        SELECT b.role, b.external_ref_id, v.assessment_status
        FROM fdd.rdf_point_bindings b
        JOIN fdd.rdf_validation_status v
          ON v.site_id = b.site_id
         AND v.equipment_uri = b.equipment_uri
         AND v.computation_id = b.computation_id
         AND v.subject_id = b.subject_id
        WHERE b.site_id = ?
          AND b.computation_id = ?
          AND b.equipment_uri = ?
          AND b.unit_evidence_valid
        ORDER BY b.role
        """,
        [site, ing.gate0_computation_id("economizer_metrics"), focus],
    ).fetchall()
    con.close()
    roles = {r[0] for r in rows}
    assert "outdoor_air_intake_damper_position_command" in roles
    assert all(r[2] == rc.ASSESSMENT_ELIGIBLE for r in rows)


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
