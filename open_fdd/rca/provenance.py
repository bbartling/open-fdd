"""Topology and RCA provenance checks (#2032 Track B)."""

from __future__ import annotations

from dataclasses import dataclass

from open_fdd.rca.graph import TopologyGraph
from open_fdd.rca.topology_sql import RdfEquipmentRow, RdfTopologyEdgeRow, is_registry_equipment


@dataclass(frozen=True)
class ProvenanceIssue:
    code: str
    detail: str


def validate_topology_edges(edge_rows: list[RdfTopologyEdgeRow]) -> list[ProvenanceIssue]:
    """Gate 0 edge rows must name medium, relation, and hop_source for every mechanical hop."""
    issues: list[ProvenanceIssue] = []
    for row in edge_rows:
        if not row.upstream_uri or not row.downstream_uri:
            issues.append(ProvenanceIssue("MISSING_ENDPOINT_URI", f"incomplete edge at site={row.site_id!r}"))
        if row.upstream_uri == row.downstream_uri:
            issues.append(ProvenanceIssue("SELF_LOOP", row.upstream_uri))
        if not row.hop_source:
            issues.append(ProvenanceIssue("MISSING_HOP_SOURCE", f"{row.upstream_uri}->{row.downstream_uri}"))
        if not row.medium:
            issues.append(ProvenanceIssue("MISSING_MEDIUM", f"{row.upstream_uri}->{row.downstream_uri}"))
        if not row.relation:
            issues.append(ProvenanceIssue("MISSING_RELATION", f"{row.upstream_uri}->{row.downstream_uri}"))
    return issues


def validate_edge_endpoint_sites(
    graph: TopologyGraph,
    edge_rows: list[RdfTopologyEdgeRow],
    *,
    site_id: str | None = None,
) -> list[ProvenanceIssue]:
    """Edge row site_id must match the RDF graph site membership of both endpoints."""
    from open_fdd.rca.topology_sql import node_belongs_to_site

    issues: list[ProvenanceIssue] = []
    for row in edge_rows:
        if site_id and row.site_id != site_id:
            continue
        for uri in (row.upstream_uri, row.downstream_uri):
            node = graph.nodes.get(uri)
            if node is None:
                continue
            if not node_belongs_to_site(node, row.site_id, graph=graph):
                issues.append(
                    ProvenanceIssue(
                        "ENDPOINT_SITE_MISMATCH",
                        f"{uri} not in site partition {row.site_id!r}",
                    )
                )
    return issues


def validate_equipment_registry(
    graph: TopologyGraph,
    equipment_rows: list[RdfEquipmentRow],
    *,
    site_id: str | None = None,
) -> list[ProvenanceIssue]:
    """Each equipment row must resolve to exactly one graph node with a stable equipment_uri."""
    issues: list[ProvenanceIssue] = []
    for row in equipment_rows:
        if site_id and row.site_id != site_id:
            continue
        node = graph.resolve_node(row.equipment_uri, site_id=row.site_id or site_id)
        if node is None:
            issues.append(ProvenanceIssue("UNRESOLVED_EQUIPMENT_URI", row.equipment_uri))
            continue
        if node.iri != row.equipment_uri:
            issues.append(ProvenanceIssue("URI_COLLISION", f"{row.equipment_uri}!={node.iri}"))
        if node.is_point:
            issues.append(ProvenanceIssue("EQUIPMENT_ROW_IS_POINT", row.equipment_uri))
    for iri, node in graph.nodes.items():
        if not is_registry_equipment(node):
            continue
        if site_id:
            from open_fdd.rca.topology_sql import node_belongs_to_site

            if not node_belongs_to_site(node, site_id, graph=graph):
                continue
        matched = [r for r in equipment_rows if r.equipment_uri == iri]
        if not matched:
            issues.append(ProvenanceIssue("EQUIPMENT_NOT_MATERIALIZED", iri))
    return issues


def assert_topology_provenance(
    graph: TopologyGraph,
    equipment_rows: list[RdfEquipmentRow],
    edge_rows: list[RdfTopologyEdgeRow],
    *,
    site_id: str | None = None,
) -> None:
    """Raise ValueError when RDF→SQL materialization would lose identity or provenance."""
    issues = (
        validate_topology_edges(edge_rows)
        + validate_equipment_registry(graph, equipment_rows, site_id=site_id)
        + validate_edge_endpoint_sites(graph, edge_rows, site_id=site_id)
    )
    if issues:
        text = "; ".join(f"{i.code}: {i.detail}" for i in issues)
        raise ValueError(f"topology provenance failed: {text}")
