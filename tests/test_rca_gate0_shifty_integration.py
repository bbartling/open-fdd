"""Gate 0 Shifty ingest (#2138) → DuckDB → graph RCA (#2142) integration."""
from __future__ import annotations

import pytest

from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rca.evidence import FaultEvidence, InMemoryEvidenceCollector, parse_utc
from open_fdd.rca.links import fault_link_rows_from_report
from open_fdd.rca.rank import analyze_rca
from open_fdd.rca.topology_sql import load_topology_duckdb

pytest.importorskip("shifty")

from open_fdd.rdf_bindings import ingest as gate0_ing  # noqa: E402
from open_fdd.rdf_bindings import sync as rb_sync  # noqa: E402
from open_fdd.rdf_bindings.units import binding_row_unit_valid  # noqa: E402


def test_gate0_contract_versions_aligned():
    schema = gate0_ing.load_gate0_schema()
    assert schema["contract_version"] == "5.2.0-gate0.2"
    assert schema["shared_constants"]["topology_medium_unspecified"] == "unspecified"
    assert schema["shared_constants"]["equipment_id_prefix"] == "equip:"
    assert schema["shared_constants"]["subject_id_prefix"] == "subj:"
    assert schema["tables"]["fdd.rdf_point_bindings"]["columns"]["subject_id"]
    assert schema["tables"]["fdd.binding_subject_map"]["primary_key"] == ["site_id", "subject_id"]
    assert "unit_evidence_valid" in schema["tables"]["fdd.rdf_point_bindings"]["columns"]


def test_shifty_duckdb_tables_feed_rca_topology_and_site_partitions(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = gate0_ing.run_pilot_ingest(tmp_path)
    shy_conn.close()

    assert tables.validation_status
    assert all("subject_id" in row for row in tables.validation_status)
    assert tables.topology_edges
    assert all(row["medium"] for row in tables.topology_edges)
    assert all(row["equipment_id"].startswith("equip:") for row in tables.equipment)
    assert tables.point_bindings
    for row in tables.point_bindings:
        assert "unit_evidence_valid" in row
        if not row["unit_evidence_valid"]:
            assert binding_row_unit_valid(row) is False
    assert any(row["unit_evidence_valid"] for row in tables.point_bindings)

    site = tables.equipment[0]["site_id"]
    ahu = sm.equip_focus_iri("ahu-fc3-full")
    vav = sm.equip_focus_iri("vav-1")

    con = duckdb.connect()
    gate0_ing.write_tables_to_duckdb(con, tables)

    graph = load_topology_duckdb(con, site_id=site)
    walked = [h.node.iri for h in graph.traverse_upstream(vav, site_id=site).ancestors]
    assert ahu in walked

    row_a = next(r for r in tables.equipment if r["equipment_uri"] == vav)
    assert graph.nodes[vav].node_id == row_a["equipment_id"]

    start = parse_utc("2026-03-01T10:00:00Z")
    collector = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(equipment_id=row_a["equipment_id"], rule_id="ZNT-HIGH", start=start, site_id=site),
            FaultEvidence(
                equipment_id=next(r["equipment_id"] for r in tables.equipment if r["equipment_uri"] == ahu),
                rule_id="SAT-HIGH",
                start=start,
                site_id=site,
            ),
        ]
    )
    report = analyze_rca(graph, collector, site_id=site, symptom_equip=row_a["equipment_id"])
    assert report.traces[0].candidates[0].equipment_iri == ahu
    links_a = fault_link_rows_from_report(report, graph, site_id=site)
    assert links_a
    assert all(link.site_id == site for link in links_a)

    tables_b = rb_sync.snapshot_tables(tables)
    site_b = "urn:ofdd-spike:site-isolated-west"
    rb_sync.rekey_site(tables_b, site_b)
    gate0_ing.write_tables_to_duckdb(con, tables_b)
    row_b = next(r for r in tables_b.equipment if r["equipment_uri"] == vav)
    assert row_b["equipment_id"] != row_a["equipment_id"]

    with pytest.raises(ValueError, match="URI alone"):
        load_topology_duckdb(con)

    graph_a = load_topology_duckdb(con, site_id=site)
    graph_b = load_topology_duckdb(con, site_id=site_b)
    assert graph_a.nodes[vav].node_id == row_a["equipment_id"]
    assert graph_b.nodes[vav].node_id == row_b["equipment_id"]

    collector_b = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(
                equipment_id=row_b["equipment_id"],
                rule_id="ZNT-HIGH",
                start=parse_utc("2026-03-01T10:15:00Z"),
                site_id=site_b,
            ),
        ]
    )
    report_b = analyze_rca(graph_b, collector_b, site_id=site_b, symptom_equip=row_b["equipment_id"])
    links_b = fault_link_rows_from_report(report_b, graph_b, site_id=site_b)
    assert all(link.site_id == site_b for link in links_b)
    assert all(link.symptom_equipment_id == row_b["equipment_id"] for link in links_b)
    assert not any(link.site_id == site for link in links_b)
    con.close()
