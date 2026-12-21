"""Gate 0 Shifty ingest (#2138) → DuckDB → graph RCA (#2142) integration."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rca.evidence import FaultEvidence, InMemoryEvidenceCollector, parse_utc
from open_fdd.rca.rank import analyze_rca
from open_fdd.rca.topology_sql import load_topology_duckdb

pytest.importorskip("shifty")

from open_fdd.rdf_bindings import ingest as gate0_ing  # noqa: E402


def test_gate0_contract_versions_aligned():
    schema = gate0_ing.load_gate0_schema()
    assert schema["contract_version"] == "5.2.0-gate0.2"
    assert schema["shared_constants"]["topology_medium_unspecified"] == "unspecified"
    assert schema["tables"]["fdd.rdf_point_bindings"]["columns"]["subject_id"]
    assert schema["tables"]["fdd.binding_subject_map"]["primary_key"] == ["site_id", "subject_id"]


def test_shifty_duckdb_tables_feed_rca_topology_and_site_partitions(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    tables, _, shy_conn = gate0_ing.run_pilot_ingest(tmp_path)
    shy_conn.close()

    assert tables.validation_status
    assert all("subject_id" in row for row in tables.validation_status)
    assert tables.topology_edges
    assert all(row["medium"] for row in tables.topology_edges)

    con = duckdb.connect()
    gate0_ing.write_tables_to_duckdb(con, tables)
    site = tables.equipment[0]["site_id"]
    ahu = sm.equip_focus_iri("ahu-fc3-full")
    vav = sm.equip_focus_iri("vav-1")

    graph = load_topology_duckdb(con, site_id=site)
    walked = [h.node.iri for h in graph.traverse_upstream(vav, site_id=site).ancestors]
    assert ahu in walked

    start = parse_utc("2026-03-01T10:00:00Z")
    collector = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(
                equipment_id=ahu,
                rule_id="SAT-HIGH",
                start=start,
                site_id=site,
            ),
            FaultEvidence(
                equipment_id=vav,
                rule_id="ZNT-HIGH",
                start=parse_utc("2026-03-01T10:15:00Z"),
                site_id=site,
            ),
        ]
    )
    report = analyze_rca(graph, collector, site_id=site, symptom_equip=vav)
    assert report.traces[0].candidates[0].equipment_iri == ahu

    shared_uri = tables.equipment[0]["equipment_uri"]
    site_b = "site-synthetic-campus-b"
    synced = datetime.now(timezone.utc).isoformat()
    base_row = tables.equipment[0]
    con.execute(
        """
        INSERT INTO fdd.rdf_equipment
        (site_id, equipment_uri, equipment_id, equipment_class, label, model_hash, synced_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            site_b,
            shared_uri,
            "equip-site-b",
            base_row["equipment_class"],
            "equip-site-b",
            base_row["model_hash"],
            synced,
        ],
    )
    for edge in tables.topology_edges:
        if edge["site_id"] != site:
            continue
        con.execute(
            """
            INSERT INTO fdd.rdf_topology_edges
            (site_id, upstream_uri, downstream_uri, relation, medium, hop_source)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                site_b,
                edge["upstream_uri"],
                edge["downstream_uri"],
                edge["relation"],
                edge["medium"],
                edge["hop_source"],
            ],
        )

    with pytest.raises(ValueError, match="URI alone"):
        load_topology_duckdb(con)

    graph_a = load_topology_duckdb(con, site_id=site)
    graph_b = load_topology_duckdb(con, site_id=site_b)
    assert graph_a.nodes[shared_uri].node_id != graph_b.nodes[shared_uri].node_id
    assert graph_a.nodes[shared_uri].node_id == base_row["equipment_id"]
    assert graph_b.nodes[shared_uri].node_id == "equip-site-b"
    con.close()
