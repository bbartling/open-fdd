"""Gate 0 SQL topology + synthetic pilot scenarios for graph RCA (#2032)."""

from __future__ import annotations

import json
import sqlite3
from importlib.resources import files
from pathlib import Path

import pytest

from open_fdd.rca.evidence import FaultEvidence, InMemoryEvidenceCollector, parse_utc
from open_fdd.rca.graph import load_graph
from open_fdd.rca.links import assert_faults_preserved, fault_link_rows_from_report
from open_fdd.rca.pilot import list_scenarios, load_scenario, run_scenario
from open_fdd.rca.provenance import assert_topology_provenance
from open_fdd.rca.rank import CandidateCause, CauseTrace, RCAReport, analyze_rca
from open_fdd.rca.report import report_to_dict
from open_fdd.rdf_bindings.subject import derive_equipment_id
from open_fdd.rca.topology_sql import (
    RdfEquipmentRow,
    RdfTopologyEdgeRow,
    equipment_rows_from_graph,
    load_topology_sqlite,
    node_belongs_to_site,
    topology_edges_from_graph,
    topology_graph_from_tables,
    upsert_topology_sqlite,
)
from open_fdd.rca.graph import GraphNode, TopologyGraph, UpstreamEdge

FIXTURES = Path(files("open_fdd.rca").joinpath("fixtures"))
EXAMPLE_PLANT = Path(files("open_fdd.rca").joinpath("data/example_plant.ttl"))


def test_s02_sql_edges_respect_site_partitions():
    result = run_scenario("S02")
    sites = {row.site_id for row in result["edge_rows"]}
    assert len(sites) >= 2
    for row in result["edge_rows"]:
        site_edges = [r for r in result["edge_rows"] if r.site_id == row.site_id]
        uris = {row.upstream_uri for row in site_edges} | {row.downstream_uri for row in site_edges}
        north = "urn:openfdd:fixture:s02:north:"
        south = "urn:openfdd:fixture:s02:south:"
        if row.site_id == "site-synthetic-north":
            assert all(u.startswith(north) for u in uris)
        if row.site_id == "site-synthetic-south":
            assert all(u.startswith(south) for u in uris)


@pytest.mark.parametrize("scenario_id", ["S00", "S01", "S02", "S03"])
def test_pilot_scenarios_match_oracle(scenario_id: str):
    result = run_scenario(scenario_id)
    report = result["report"]
    oracle = result["oracle"]
    assert result["topology_source"] == "rdf/223p"

    if scenario_id == "S00":
        assert report.common_causes[0].root_equipment == oracle["common_cause_root_equipment"]
        assert report.common_causes[0].root_rule == oracle["common_cause_root_rule"]
        assert report.common_causes[0].downstream_symptom_count == oracle["downstream_symptom_count"]
        assert len(result["fault_links"]) >= oracle["min_fault_links"]

    if scenario_id == "S01":
        unlinked = next(t for t in report.traces if t.symptom_equipment == "zone-unlinked")
        assert unlinked.unknown_upstream is True
        assert oracle.get("must_not_link_unlinked_to_ahu")
        ahu_uri = next(
            row.equipment_uri
            for row in result["equipment_rows"]
            if row.equipment_uri.endswith(":ahu-1")
        )
        ahu_registry = next(
            row.equipment_id for row in result["equipment_rows"] if row.equipment_uri == ahu_uri
        )
        unlinked_links = [
            link
            for link in result["fault_links"]
            if link.symptom_equipment_uri.endswith(":zone-unlinked")
            or link.symptom_equipment_id == "zone-unlinked"
        ]
        assert not any(
            link.root_equipment_uri == ahu_uri or link.root_equipment_id == ahu_registry
            for link in unlinked_links
        )

    if scenario_id == "S02":
        assert len(report.traces) == oracle["trace_count"]
        root_iris = {t.candidates[0].equipment_iri for t in report.traces if t.candidates}
        assert root_iris == set(oracle["distinct_root_iris"])
        assert not report.common_causes

    if scenario_id == "S03":
        tr = report.traces[0]
        assert tr.candidates[0].equipment_id == oracle["top_candidate_equipment"]
        assert tr.candidates[0].precedence == oracle["top_precedence"]


def test_track_b_scenario_json_has_no_parallel_topology_model():
    for scenario_id in ("S00", "S01", "S02", "S03"):
        payload = load_scenario(scenario_id)
        assert payload.get("topology_ttl")
        assert "equipment" not in payload
        assert "topology_edges" not in payload
        assert _scenario_ttl_path(scenario_id).is_file()


def _scenario_ttl_path(scenario_id: str) -> Path:
    for item in list_scenarios():
        if item["id"] == scenario_id:
            return FIXTURES / item["path"] / "topology.ttl"
    raise KeyError(scenario_id)


def test_track_b_fault_links_use_stable_equipment_uris():
    result = run_scenario("S00")
    for link in result["fault_links"]:
        assert link.symptom_equipment_uri.startswith("urn:")
        assert link.root_equipment_uri.startswith("urn:")
        assert link.symptom_equipment_id
        assert link.root_equipment_id


def test_sql_topology_matches_rdf_plant_projection():
    ttl_graph = load_graph(EXAMPLE_PLANT)
    site = "Example Building"
    projected = topology_edges_from_graph(ttl_graph, site)
    eq_rows = equipment_rows_from_graph(ttl_graph, site)
    sql_graph = topology_graph_from_tables(eq_rows, projected, site_id=site)
    assert_topology_provenance(ttl_graph, eq_rows, projected, site_id=site)

    collector = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(
                equipment_id="ahu-1",
                rule_id="SAT-HIGH",
                start=parse_utc("2026-11-24T10:00:00Z"),
                end=parse_utc("2026-11-24T12:00:00Z"),
            ),
            FaultEvidence(
                equipment_id="zone-1",
                rule_id="ZNT-HIGH",
                start=parse_utc("2026-11-24T10:15:00Z"),
                end=parse_utc("2026-11-24T12:00:00Z"),
            ),
        ]
    )
    ttl_trace = analyze_rca(ttl_graph, collector, site_id=site, symptom_equip="zone-1").traces[0]
    sql_trace = analyze_rca(sql_graph, collector, site_id=site, symptom_equip="zone-1").traces[0]
    assert ttl_trace.candidates[0].equipment_iri == sql_trace.candidates[0].equipment_iri
    assert ttl_trace.candidates[0].equipment_id == "ahu-1"
    assert sql_trace.candidates[0].equipment_id.startswith("equip:")


def test_fault_links_reject_cross_site_resolve_alias():
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "first"),
        RdfEquipmentRow("a", "urn:third", "id3", "urn:AHU", "last"),
    ]
    graph = topology_graph_from_tables(equipment, [])
    assert graph.resolve_node("id1", site_id="a") is None
    report = RCAReport(
        traces=[
            CauseTrace(
                symptom_equipment="id3",
                symptom_rule="ZNT-HIGH",
                symptom_site="a",
                symptom_start=None,
                symptom_end=None,
                upstream_status="traced",
                unknown_upstream=False,
                unknown_upstream_at=[],
                candidates=[
                    CandidateCause(
                        equipment_id="id1",
                        equipment_iri="",
                        rule_id="SAT-HIGH",
                        hop_distance=1,
                        confidence=0.9,
                        share=1.0,
                        cause_chain=("id1", "id3"),
                        relations=("feeds",),
                        downstream_symptoms_explained=1,
                    )
                ],
            )
        ],
        common_causes=[],
        totals={},
    )
    links = fault_link_rows_from_report(report, graph, site_id="a")
    assert links == []


def test_fault_links_reject_cross_site_candidate_iri():
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "first"),
        RdfEquipmentRow("a", "urn:third", "id3", "urn:AHU", "last"),
    ]
    graph = topology_graph_from_tables(equipment, [])
    report = RCAReport(
        traces=[
            CauseTrace(
                symptom_equipment="urn:third",
                symptom_rule="ZNT-HIGH",
                symptom_site="a",
                symptom_start=None,
                symptom_end=None,
                upstream_status="traced",
                unknown_upstream=False,
                unknown_upstream_at=[],
                candidates=[
                    CandidateCause(
                        equipment_id="id1",
                        equipment_iri="urn:ahu",
                        rule_id="SAT-HIGH",
                        hop_distance=1,
                        confidence=0.9,
                        share=1.0,
                        cause_chain=("urn:ahu", "urn:third"),
                        relations=("feeds",),
                        downstream_symptoms_explained=1,
                    )
                ],
            )
        ],
        common_causes=[],
        totals={},
    )
    links = fault_link_rows_from_report(report, graph, site_id="a")
    assert links == []


def test_fault_links_same_site_partition_positive():
    equipment = [
        RdfEquipmentRow("a", "urn:plant", "id3", "urn:AHU", "plant"),
        RdfEquipmentRow("a", "urn:third", "id3b", "brick:VAV", "vav"),
    ]
    edges = [
        RdfTopologyEdgeRow("a", "urn:plant", "urn:third", "feeds", "air", "brick_feeds"),
    ]
    graph = topology_graph_from_tables(equipment, edges, site_id="a")
    report = RCAReport(
        traces=[
            CauseTrace(
                symptom_equipment="id3b",
                symptom_rule="ZNT-HIGH",
                symptom_site="a",
                symptom_start=None,
                symptom_end=None,
                upstream_status="traced",
                unknown_upstream=False,
                unknown_upstream_at=[],
                candidates=[
                    CandidateCause(
                        equipment_id="id3",
                        equipment_iri="urn:plant",
                        rule_id="SAT-HIGH",
                        hop_distance=1,
                        confidence=0.9,
                        share=1.0,
                        cause_chain=("urn:plant", "urn:third"),
                        relations=("feeds",),
                        downstream_symptoms_explained=1,
                    )
                ],
            )
        ],
        common_causes=[],
        totals={},
    )
    links = fault_link_rows_from_report(report, graph, site_id="a")
    assert len(links) == 1
    assert links[0].root_equipment_uri == "urn:plant"
    assert links[0].root_equipment_id == derive_equipment_id("a", "urn:plant")


def test_fault_links_keep_unresolved_alias_when_not_in_graph():
    graph = topology_graph_from_tables([], [])
    report = RCAReport(
        traces=[
            CauseTrace(
                symptom_equipment="zone-missing",
                symptom_rule="ZNT-HIGH",
                symptom_site="a",
                symptom_start=None,
                symptom_end=None,
                upstream_status="unknown_upstream",
                unknown_upstream=True,
                unknown_upstream_at=[],
                candidates=[],
            )
        ],
        common_causes=[],
        totals={},
    )
    links = fault_link_rows_from_report(report, graph, site_id="a")
    assert links == []


def test_equipment_export_partitions_distinct_gate0_site_keys():
    """Graph built from SQL rows: export must not merge site_id A and a via inherited tokens."""
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "first"),
        RdfEquipmentRow("a", "urn:third", "id3", "urn:AHU", "last"),
    ]
    graph = topology_graph_from_tables(equipment, [])
    rows_a_upper = equipment_rows_from_graph(graph, site_id="A")
    rows_a_lower = equipment_rows_from_graph(graph, site_id="a")
    assert {r.equipment_uri for r in rows_a_upper} == {"urn:ahu"}
    assert {r.site_id for r in rows_a_upper} == {"A"}
    assert {r.equipment_uri for r in rows_a_lower} == {"urn:third"}
    assert {r.site_id for r in rows_a_lower} == {"a"}


def test_edge_export_partitions_distinct_gate0_site_keys():
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "first"),
        RdfEquipmentRow("A", "urn:zone", "z1", "brick:Zone", "zone"),
        RdfEquipmentRow("a", "urn:plant", "id3", "urn:AHU", "last"),
        RdfEquipmentRow("a", "urn:vav", "v1", "brick:VAV", "vav"),
    ]
    edges_a = [
        RdfTopologyEdgeRow("A", "urn:ahu", "urn:zone", "feeds", "air", "brick_feeds"),
    ]
    edges_b = [
        RdfTopologyEdgeRow("a", "urn:plant", "urn:vav", "feeds", "air", "brick_feeds"),
    ]
    graph = topology_graph_from_tables(equipment, edges_a + edges_b)
    upper = topology_edges_from_graph(graph, site_id="A")
    lower = topology_edges_from_graph(graph, site_id="a")
    assert {e.upstream_uri for e in upper} <= {"urn:ahu"}
    assert {e.downstream_uri for e in upper} <= {"urn:zone", "urn:ahu"}
    assert all(e.site_id == "A" for e in upper)
    assert {e.upstream_uri for e in lower} <= {"urn:plant"}
    assert all(e.site_id == "a" for e in lower)


def test_gate0_site_ids_are_case_sensitive():
    node_upper = GraphNode(
        iri="urn:x",
        node_id="id1",
        label="x",
        site_id="A",
        site_iri="",
        site_ids=("A",),
    )
    node_lower = GraphNode(
        iri="urn:y",
        node_id="id2",
        label="y",
        site_id="a",
        site_iri="",
        site_ids=("a",),
    )
    assert node_belongs_to_site(node_upper, "a") is False
    assert node_belongs_to_site(node_lower, "a") is True


def test_inherited_site_alias_matches_case_insensitive():
    ahu = GraphNode(
        iri="urn:ahu",
        node_id="ahu-1",
        label="AHU",
        site_id="A",
        site_iri="",
        site_ids=("A", "Campus-West"),
    )
    vav = GraphNode(
        iri="urn:vav",
        node_id="vav-1",
        label="VAV",
        site_id="",
        site_iri="",
        site_ids=(),
        equip_types=("brick:VAV",),
    )
    graph = TopologyGraph(
        nodes={"urn:ahu": ahu, "urn:vav": vav},
        upstream_edges={
            "urn:vav": [
                UpstreamEdge(upstream_iri="urn:ahu", downstream_iri="urn:vav", predicate="brick:feeds")
            ]
        },
    )
    assert node_belongs_to_site(vav, "campus-west", graph=graph) is True
    assert node_belongs_to_site(vav, "a", graph=graph) is False
    assert "urn:vav" in {r.equipment_uri for r in equipment_rows_from_graph(graph, "campus-west")}


def test_fault_links_reject_foreign_symptom_uri():
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "first"),
        RdfEquipmentRow("a", "urn:third", "id3", "urn:AHU", "last"),
    ]
    graph = topology_graph_from_tables(equipment, [])
    report = RCAReport(
        traces=[
            CauseTrace(
                symptom_equipment="urn:ahu",
                symptom_rule="ZNT-HIGH",
                symptom_site="a",
                symptom_start=None,
                symptom_end=None,
                upstream_status="traced",
                unknown_upstream=False,
                unknown_upstream_at=[],
                candidates=[
                    CandidateCause(
                        equipment_id="id3",
                        equipment_iri="urn:third",
                        rule_id="SAT-HIGH",
                        hop_distance=1,
                        confidence=0.9,
                        share=1.0,
                        cause_chain=("urn:third",),
                        relations=("feeds",),
                        downstream_symptoms_explained=1,
                    )
                ],
            )
        ],
        common_causes=[],
        totals={},
    )
    assert fault_link_rows_from_report(report, graph, site_id="a") == []


def test_fault_links_foreign_alias_with_unknown_iri_skipped():
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "first"),
        RdfEquipmentRow("a", "urn:third", "id3", "urn:AHU", "last"),
    ]
    graph = topology_graph_from_tables(equipment, [])
    report = RCAReport(
        traces=[
            CauseTrace(
                symptom_equipment="id3",
                symptom_rule="ZNT-HIGH",
                symptom_site="a",
                symptom_start=None,
                symptom_end=None,
                upstream_status="traced",
                unknown_upstream=False,
                unknown_upstream_at=[],
                candidates=[
                    CandidateCause(
                        equipment_id="id1",
                        equipment_iri="urn:missing-but-foreign",
                        rule_id="SAT-HIGH",
                        hop_distance=1,
                        confidence=0.9,
                        share=1.0,
                        cause_chain=(),
                        relations=("feeds",),
                        downstream_symptoms_explained=1,
                    )
                ],
            )
        ],
        common_causes=[],
        totals={},
    )
    assert fault_link_rows_from_report(report, graph, site_id="a") == []


def test_inherited_site_partition_rejects_case_mismatch():
    ahu = GraphNode(
        iri="urn:ahu",
        node_id="ahu-1",
        label="AHU",
        site_id="A",
        site_iri="",
        site_ids=("A",),
    )
    vav = GraphNode(
        iri="urn:vav",
        node_id="vav-1",
        label="VAV",
        site_id="",
        site_iri="",
        site_ids=(),
        equip_types=("brick:VAV",),
    )
    graph = TopologyGraph(
        nodes={"urn:ahu": ahu, "urn:vav": vav},
        upstream_edges={
            "urn:vav": [
                UpstreamEdge(upstream_iri="urn:ahu", downstream_iri="urn:vav", predicate="brick:feeds")
            ]
        },
    )
    assert node_belongs_to_site(vav, "A", graph=graph) is True
    assert node_belongs_to_site(vav, "a", graph=graph) is False
    assert "urn:vav" in {r.equipment_uri for r in equipment_rows_from_graph(graph, "A")}
    assert "urn:vav" not in {r.equipment_uri for r in equipment_rows_from_graph(graph, "a")}


def test_node_belongs_to_site_inherits_upstream_partition():
    ahu = GraphNode(
        iri="urn:ahu",
        node_id="ahu-1",
        label="AHU",
        site_id="site-A",
        site_iri="",
        site_ids=("site-A",),
    )
    zone = GraphNode(
        iri="urn:vav",
        node_id="vav-1",
        label="VAV",
        site_id="",
        site_iri="",
        site_ids=(),
        equip_types=("brick:VAV",),
    )
    graph = TopologyGraph(
        nodes={"urn:ahu": ahu, "urn:vav": zone},
        upstream_edges={
            "urn:vav": [
                UpstreamEdge(upstream_iri="urn:ahu", downstream_iri="urn:vav", predicate="brick:feeds")
            ]
        },
    )
    assert node_belongs_to_site(zone, "site-A", graph=graph) is True
    assert "urn:vav" in {r.equipment_uri for r in equipment_rows_from_graph(graph, "site-A")}


def test_sql_roundtrip_keeps_uri_local_id_alias():
    uri = "urn:test:ahu-1"
    site = "site-A"
    eq_id = derive_equipment_id(site, uri)
    graph = topology_graph_from_tables(
        [RdfEquipmentRow(site, uri, eq_id, label="West AHU")],
        [],
        site_id=site,
    )
    assert graph.resolve_node("ahu-1", site_id=site) is not None


def test_s00_fault_link_ids_match_registry_projection():
    result = run_scenario("S00")
    by_uri = {row.equipment_uri: row.equipment_id for row in result["equipment_rows"]}
    for link in result["fault_links"]:
        assert link.symptom_equipment_id == by_uri.get(
            link.symptom_equipment_uri, link.symptom_equipment_id
        )
        assert link.root_equipment_id == by_uri.get(link.root_equipment_uri, link.root_equipment_id)
        assert link.symptom_equipment_id.startswith("equip:")


def test_equipment_export_site_membership_ignores_equipment_aliases():
    """Equipment label/URI must not match a different site's partition id (Codex on 71a4e333)."""
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "B"),
        RdfEquipmentRow("B", "urn:other", "id2", "urn:AHU", "normal"),
    ]
    graph = topology_graph_from_tables(equipment, [])
    rows_b = equipment_rows_from_graph(graph, site_id="B")
    uris_b = {row.equipment_uri for row in rows_b}
    assert uris_b == {"urn:other"}
    assert all(row.site_id == "B" for row in rows_b)


def test_edge_export_site_membership_ignores_equipment_aliases():
    """Projected edges must not follow equipment labels that collide with another site id."""
    equipment = [
        RdfEquipmentRow("A", "urn:ahu", "id1", "urn:AHU", "B"),
        RdfEquipmentRow("A", "urn:zone", "zone-a", "brick:Zone", "zone"),
        RdfEquipmentRow("B", "urn:other", "id2", "urn:AHU", "normal"),
    ]
    edges = [
        RdfTopologyEdgeRow("A", "urn:ahu", "urn:zone", "feeds", "air", "brick_feeds"),
    ]
    graph = topology_graph_from_tables(equipment, edges, site_id="A")
    rows_b = topology_edges_from_graph(graph, site_id="B")
    assert rows_b == []


def test_topology_graph_partitions_by_site_when_uri_reused():
    """Gate 0 keys (site_id, equipment_uri); TopologyGraph keys nodes by URI only."""
    shared_uri = "urn:openfdd:fixture:shared:unit"
    site_a = "site-synthetic-campus-a"
    site_b = "site-synthetic-campus-b"
    equipment = [
        RdfEquipmentRow(site_a, shared_uri, "equip-a", label="A"),
        RdfEquipmentRow(site_b, shared_uri, "equip-b", label="B"),
    ]
    edges = [
        RdfTopologyEdgeRow(site_a, "urn:openfdd:fixture:a:plant", shared_uri, "feeds", "air", "brick_feeds"),
        RdfTopologyEdgeRow(site_b, "urn:openfdd:fixture:b:plant", shared_uri, "feeds", "air", "brick_feeds"),
    ]
    with pytest.raises(ValueError, match="TopologyGraph nodes key on URI alone"):
        topology_graph_from_tables(equipment, edges)

    graph_a = topology_graph_from_tables(equipment, edges, site_id=site_a)
    graph_b = topology_graph_from_tables(equipment, edges, site_id=site_b)
    assert graph_a.nodes[shared_uri].node_id == "equip-a"
    assert graph_b.nodes[shared_uri].node_id == "equip-b"
    assert graph_a.traverse_upstream("equip-a", site_id=site_a).ancestors[0].node.node_id == "plant"
    assert graph_b.traverse_upstream("equip-b", site_id=site_b).ancestors[0].node.node_id == "plant"


def test_topology_sqlite_site_filter_isolates_cross_site_evidence():
    """SQLite round-trip must select site_id before graph build when URIs repeat."""
    shared_uri = "urn:openfdd:fixture:shared:unit"
    site_a = "site-synthetic-campus-a"
    site_b = "site-synthetic-campus-b"
    plant_a = "urn:openfdd:fixture:a:plant"
    plant_b = "urn:openfdd:fixture:b:plant"
    equipment = [
        RdfEquipmentRow(site_a, plant_a, "plant", label="plant"),
        RdfEquipmentRow(site_a, shared_uri, "unit-a", label="unit-a"),
        RdfEquipmentRow(site_b, plant_b, "plant", label="plant"),
        RdfEquipmentRow(site_b, shared_uri, "unit-b", label="unit-b"),
    ]
    edges = [
        RdfTopologyEdgeRow(site_a, plant_a, shared_uri, "feeds", "air", "brick_feeds"),
        RdfTopologyEdgeRow(site_b, plant_b, shared_uri, "feeds", "air", "brick_feeds"),
    ]
    conn = sqlite3.connect(":memory:")
    upsert_topology_sqlite(conn, equipment, edges)
    with pytest.raises(ValueError, match="URI alone"):
        load_topology_sqlite(conn)
    graph_a = load_topology_sqlite(conn, site_id=site_a)
    graph_b = load_topology_sqlite(conn, site_id=site_b)
    start = parse_utc("2026-03-01T10:00:00Z")
    collector_a = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(equipment_id="plant", rule_id="SAT-HIGH", start=start, site_id=site_a),
            FaultEvidence(
                equipment_id="unit-a",
                rule_id="ZNT-HIGH",
                start=parse_utc("2026-03-01T10:10:00Z"),
                site_id=site_a,
            ),
        ]
    )
    collector_b = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(equipment_id="plant", rule_id="SAT-HIGH", start=start, site_id=site_b),
            FaultEvidence(
                equipment_id="unit-b",
                rule_id="ZNT-HIGH",
                start=parse_utc("2026-03-01T10:10:00Z"),
                site_id=site_b,
            ),
        ]
    )
    tr_a = analyze_rca(graph_a, collector_a, site_id=site_a, symptom_equip="unit-a").traces[0]
    tr_b = analyze_rca(graph_b, collector_b, site_id=site_b, symptom_equip="unit-b").traces[0]
    assert tr_a.candidates[0].equipment_id == "plant"
    assert tr_b.candidates[0].equipment_id == "plant"
    assert tr_a.candidates[0].equipment_iri == plant_a
    assert tr_b.candidates[0].equipment_iri == plant_b
    conn.close()


def test_sqlite_loader_roundtrip():
    result = run_scenario("S00")
    eq_rows = result["equipment_rows"]
    edge_rows = result["edge_rows"]
    site = load_scenario("S00")["site_id"]
    conn = sqlite3.connect(":memory:")
    upsert_topology_sqlite(conn, eq_rows, edge_rows)
    graph = load_topology_sqlite(conn, site_id=site)
    conn.close()
    by_label = {r.label: r.equipment_id for r in eq_rows}
    tr = graph.traverse_upstream("zone-1", site_id=site)
    walked = [h.node.node_id for h in tr.ancestors]
    assert walked == [by_label["vav-1"], by_label["ahu-1"], by_label["chiller-1"]]


def test_fault_links_are_additive():
    result = run_scenario("S00")
    report = result["report"]
    payload = load_scenario("S00")
    graph = load_graph(_scenario_ttl_path("S00").read_text(encoding="utf-8"))
    collector = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(
                equipment_id=row["equipment_id"],
                rule_id=row["rule_id"],
                start=parse_utc(row["start"]),
                end=parse_utc(row["end"]),
                site_id=payload["site_id"],
            )
            for row in payload["faults"]
        ]
    )
    before = list(collector.all_faults())
    rep2 = analyze_rca(graph, collector, site_id=payload["site_id"])
    after = list(collector.all_faults())
    assert_faults_preserved(before, after)
    assert len(rep2.traces) == len(report.traces)
    links = fault_link_rows_from_report(report, graph, site_id=payload["site_id"])
    assert links
    assert all(l.site_id == payload["site_id"] for l in links)


def test_contract_manifest_and_report_schema():
    from open_fdd.rdf_bindings.ingest import load_gate0_schema

    contract = json.loads(
        (Path(files("open_fdd.rca").joinpath("contract/manifest.json"))).read_text(encoding="utf-8")
    )
    gate0 = load_gate0_schema()
    assert contract["contract_version"] == gate0["contract_version"] == "5.2.0-gate0.2"
    assert "fdd.rca_fault_link" in contract["tables_extension"]
    assert "fdd.rdf_topology_edges" in gate0["tables"]
    assert contract["track_b_principles"]["fault_preservation"]

    payload = report_to_dict(run_scenario("S00")["report"])
    assert payload["report_version"] == contract["report"]["report_version"]
    assert payload["units"] == "SI"
    assert "next_checks" in payload


def test_pilot_manifest_lists_all_scenarios():
    ids = {s["id"] for s in list_scenarios()}
    assert ids == {"S00", "S01", "S02", "S03"}
    assert (FIXTURES / "S00_plant_ahu_vav_zone" / "scenario.json").is_file()
    assert (FIXTURES / "S00_plant_ahu_vav_zone" / "topology.ttl").is_file()
