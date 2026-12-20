"""Run packaged synthetic RCA pilot scenarios (Gate 0 SQL topology + oracle checks)."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from open_fdd.rca.evidence import FaultEvidence, InMemoryEvidenceCollector, parse_utc
from open_fdd.rca.links import assert_faults_preserved, fault_link_rows_from_report
from open_fdd.rca.rank import analyze_rca
from open_fdd.rca.topology_sql import rows_from_mappings, topology_graph_from_tables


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


def run_scenario(scenario_id: str) -> dict[str, Any]:
    """Execute one fixture and return the advisory report plus additive fault-link rows."""
    payload = load_scenario(scenario_id)
    eq_rows, edge_rows = rows_from_mappings(payload["equipment"], payload["topology_edges"])
    site_id = payload.get("site_id")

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
    before = collector.all_faults()
    graph = topology_graph_from_tables(eq_rows, edge_rows, site_id=site_id)
    report = analyze_rca(graph, collector, site_id=site_id)
    after = collector.all_faults()
    assert_faults_preserved(before, after)
    links = fault_link_rows_from_report(report, graph, site_id=site_id)
    return {"scenario_id": scenario_id, "report": report, "fault_links": links, "oracle": payload.get("oracle", {})}