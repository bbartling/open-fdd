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
from open_fdd.rca.rank import analyze_rca
from open_fdd.rca.report import report_to_dict
from open_fdd.rca.topology_sql import (
    load_topology_sqlite,
    rows_from_mappings,
    topology_edges_from_graph,
    topology_graph_from_tables,
    upsert_topology_sqlite,
)

FIXTURES = Path(files("open_fdd.rca").joinpath("fixtures"))
EXAMPLE_PLANT = Path(files("open_fdd.rca").joinpath("data/example_plant.ttl"))


@pytest.mark.parametrize("scenario_id", ["S00", "S01", "S02", "S03"])
def test_pilot_scenarios_match_oracle(scenario_id: str):
    result = run_scenario(scenario_id)
    report = result["report"]
    oracle = result["oracle"]

    if scenario_id == "S00":
        assert report.common_causes[0].root_equipment == oracle["common_cause_root_equipment"]
        assert report.common_causes[0].root_rule == oracle["common_cause_root_rule"]
        assert report.common_causes[0].downstream_symptom_count == oracle["downstream_symptom_count"]
        assert len(result["fault_links"]) >= oracle["min_fault_links"]

    if scenario_id == "S01":
        unlinked = next(t for t in report.traces if t.symptom_equipment == "zone-unlinked")
        assert unlinked.unknown_upstream is True
        assert all(l.root_equipment_id != "ahu-1" for l in result["fault_links"] if l.symptom_equipment_id == "zone-unlinked")

    if scenario_id == "S02":
        assert len(report.traces) == oracle["trace_count"]
        root_iris = {t.candidates[0].equipment_iri for t in report.traces if t.candidates}
        assert root_iris == set(oracle["distinct_root_iris"])
        assert not report.common_causes

    if scenario_id == "S03":
        tr = report.traces[0]
        assert tr.candidates[0].equipment_id == oracle["top_candidate_equipment"]
        assert tr.candidates[0].precedence == oracle["top_precedence"]


def test_sql_topology_matches_rdf_plant_projection():
    ttl_graph = load_graph(EXAMPLE_PLANT)
    site = "Example Building"
    projected = topology_edges_from_graph(ttl_graph, site)
    equipment = [
        {
            "site_id": site,
            "equipment_uri": node.iri,
            "equipment_id": node.node_id,
            "equipment_class": node.equip_types[0] if node.equip_types else "",
            "label": node.label,
        }
        for node in ttl_graph.nodes.values()
        if not node.is_point and node.site_id == site
    ]
    eq_rows, _ = rows_from_mappings(equipment, [])
    sql_graph = topology_graph_from_tables(eq_rows, projected, site_id=site)

    collector = InMemoryEvidenceCollector(
        faults=[
            FaultEvidence(equipment_id="ahu-1", rule_id="SAT-HIGH", start=parse_utc("2026-11-24T10:00:00Z"), end=parse_utc("2026-11-24T12:00:00Z")),
            FaultEvidence(equipment_id="zone-1", rule_id="ZNT-HIGH", start=parse_utc("2026-11-24T10:15:00Z"), end=parse_utc("2026-11-24T12:00:00Z")),
        ]
    )
    ttl_trace = analyze_rca(ttl_graph, collector, site_id=site, symptom_equip="zone-1").traces[0]
    sql_trace = analyze_rca(sql_graph, collector, site_id=site, symptom_equip="zone-1").traces[0]
    assert ttl_trace.candidates[0].equipment_id == sql_trace.candidates[0].equipment_id == "ahu-1"


def test_sqlite_loader_roundtrip():
    payload = load_scenario("S00")
    eq_rows, edge_rows = rows_from_mappings(payload["equipment"], payload["topology_edges"])
    conn = sqlite3.connect(":memory:")
    upsert_topology_sqlite(conn, eq_rows, edge_rows)
    graph = load_topology_sqlite(conn, site_id=payload["site_id"])
    conn.close()
    tr = graph.traverse_upstream("zone-1", site_id=payload["site_id"])
    walked = [h.node.node_id for h in tr.ancestors]
    assert walked == ["vav-1", "ahu-1", "chiller-1"]


def test_fault_links_are_additive():
    payload = load_scenario("S00")
    eq_rows, edge_rows = rows_from_mappings(payload["equipment"], payload["topology_edges"])
    graph = topology_graph_from_tables(eq_rows, edge_rows, site_id=payload["site_id"])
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
    report = analyze_rca(graph, collector, site_id=payload["site_id"])
    after = list(collector.all_faults())
    assert_faults_preserved(before, after)
    links = fault_link_rows_from_report(report, graph, site_id=payload["site_id"])
    assert links
    assert all(l.site_id == payload["site_id"] for l in links)


def test_contract_manifest_and_report_schema():
    contract = json.loads(
        (Path(files("open_fdd.rca").joinpath("contract/manifest.json"))).read_text(encoding="utf-8")
    )
    assert contract["contract_version"].startswith("5.2.0")
    assert "fdd.rdf_topology_edges" in contract["tables"]
    assert "fdd.rca_fault_link" in contract["tables"]

    payload = report_to_dict(run_scenario("S00")["report"])
    assert payload["report_version"] == contract["report"]["report_version"]
    assert payload["units"] == "SI"
    assert "next_checks" in payload


def test_pilot_manifest_lists_all_scenarios():
    ids = {s["id"] for s in list_scenarios()}
    assert ids == {"S00", "S01", "S02", "S03"}
    assert (FIXTURES / "S00_plant_ahu_vav_zone" / "scenario.json").is_file()