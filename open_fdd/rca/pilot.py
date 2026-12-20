"""Run packaged synthetic RCA pilot scenarios (authoritative RDF + Gate 0 SQL projection)."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from open_fdd.rca.evidence import FaultEvidence, InMemoryEvidenceCollector, parse_utc
from open_fdd.rca.graph import load_graph
from open_fdd.rca.links import assert_faults_preserved, fault_link_rows_from_report
from open_fdd.rca.provenance import assert_topology_provenance
from open_fdd.rca.rank import analyze_rca
from open_fdd.rca.topology_sql import equipment_rows_from_graph, topology_edges_from_graph


def _scenario_root() -> Path:
    return Path(files("open_fdd.rca").joinpath("fixtures"))


def list_scenarios() -> list[dict[str, str]]:
    manifest = json.loads((_scenario_root() / "manifest.json").read_text(encoding="utf-8"))
    return list(manifest["scenarios"])


def load_scenario(scenario_id: str) -> dict[str, Any]:
    for item in list_scenarios():
        if item["id"] == scenario_id:
            path = _scenario_root() / item["path"] / "scenario.json"
            return json.loads(path.read_text(encoding="utf-8"))
    raise KeyError(f"Unknown RCA pilot scenario {scenario_id!r}")


def _scenario_dir(scenario_id: str) -> Path:
    for item in list_scenarios():
        if item["id"] == scenario_id:
            return _scenario_root() / item["path"]
    raise KeyError(scenario_id)


def load_authoritative_graph(scenario_id: str) -> tuple[Any, str | None]:
    """Load ASHRAE 223P / Brick Turtle topology (authoritative; not a JSON building model)."""
    payload = load_scenario(scenario_id)
    scenario_dir = _scenario_dir(scenario_id)
    ttl_name = str(payload.get("topology_ttl") or "topology.ttl")
    ttl_path = scenario_dir / ttl_name
    if not ttl_path.is_file():
        raise FileNotFoundError(f"Missing authoritative topology TTL for {scenario_id}: {ttl_path}")
    graph = load_graph(ttl_path.read_text(encoding="utf-8"))
    return graph, payload.get("site_id")


def run_scenario(scenario_id: str) -> dict[str, Any]:
    """Execute one fixture and return the advisory report plus additive fault-link rows."""
    payload = load_scenario(scenario_id)
    graph, site_id = load_authoritative_graph(scenario_id)
    partition = site_id or ""
    equipment_rows = equipment_rows_from_graph(graph, partition)
    edge_rows = []
    if site_id:
        edge_rows = topology_edges_from_graph(graph, site_id)
    else:
        sites = sorted({row.site_id for row in equipment_rows if row.site_id})
        for sid in sites:
            edge_rows.extend(topology_edges_from_graph(graph, sid))
    assert_topology_provenance(graph, equipment_rows, edge_rows, site_id=site_id)

    collector_faults = []
    for row in payload["faults"]:
        collector_faults.append(
            FaultEvidence(
                equipment_id=str(row["equipment_id"]),
                rule_id=str(row["rule_id"]),
                start=parse_utc(row["start"]) if row.get("start") else None,
                end=parse_utc(row["end"]) if row.get("end") else None,
                p_real=row.get("p_real"),
                p_false_positive=row.get("p_false_positive"),
                site_id=str(row.get("site_id") or site_id or ""),
            )
        )
    collector = InMemoryEvidenceCollector(faults=collector_faults)
    before = list(collector.all_faults())
    report = analyze_rca(graph, collector, site_id=site_id)
    after = list(collector.all_faults())
    assert_faults_preserved(before, after)
    links = fault_link_rows_from_report(report, graph, site_id=site_id)
    return {
        "scenario_id": scenario_id,
        "report": report,
        "fault_links": links,
        "oracle": payload.get("oracle", {}),
        "topology_source": "rdf/223p",
        "equipment_rows": equipment_rows,
        "edge_rows": edge_rows,
    }
