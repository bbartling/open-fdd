"""Materialize additive ``fdd.rca_fault_link`` rows from an advisory :class:`~open_fdd.rca.rank.RCAReport`."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from open_fdd.rdf_bindings.subject import derive_equipment_id
from open_fdd.rca.evidence import FaultEvidence
from open_fdd.rca.graph import GraphNode, TopologyGraph
from open_fdd.rca.rank import RCAReport
from open_fdd.rca.topology_sql import node_belongs_to_site

LINK_COLUMNS = (
    "site_id",
    "link_id",
    "symptom_equipment_uri",
    "symptom_equipment_id",
    "symptom_rule_id",
    "symptom_window_start",
    "symptom_window_end",
    "root_equipment_uri",
    "root_equipment_id",
    "root_rule_id",
    "candidate_rank",
    "confidence",
    "share",
    "precedence",
    "topology_source",
    "inferred",
    "cause_chain_json",
    "relations_json",
    "model_hash",
    "created_at",
)


@dataclass(frozen=True)
class RcaFaultLinkRow:
    site_id: str
    link_id: str
    symptom_equipment_uri: str
    symptom_equipment_id: str
    symptom_rule_id: str
    symptom_window_start: str | None
    symptom_window_end: str | None
    root_equipment_uri: str
    root_equipment_id: str
    root_rule_id: str
    candidate_rank: int
    confidence: float | None
    share: float | None
    precedence: str | None
    topology_source: str
    inferred: bool
    cause_chain_json: str
    relations_json: str | None
    model_hash: str | None
    created_at: str


def _link_id(site_id: str, parts: tuple[str, ...]) -> str:
    digest = hashlib.sha256("|".join((site_id, *parts)).encode("utf-8")).hexdigest()
    return digest[:32]


def _resolve_for_partition(
    graph: TopologyGraph,
    identifier: str,
    site_id: str,
) -> GraphNode | None:
    node = graph.resolve_node(identifier, site_id=site_id)
    if node is None or not node_belongs_to_site(node, site_id, graph=graph):
        return None
    return node


def _iri_in_partition(graph: TopologyGraph, equipment_iri: str, site_id: str) -> bool:
    if not equipment_iri or equipment_iri not in graph.nodes:
        return True
    return node_belongs_to_site(graph.nodes[equipment_iri], site_id, graph=graph)


def _identifier_known_foreign(
    graph: TopologyGraph,
    identifier: str,
    site_id: str,
) -> bool:
    """True when ``identifier`` resolves only to equipment outside ``site_id``."""
    if not identifier:
        return False
    if identifier in graph.nodes:
        return not node_belongs_to_site(graph.nodes[identifier], site_id, graph=graph)
    alias_iris = graph.iris_matching_alias(identifier, site_id=None)
    if not alias_iris:
        return False
    return not any(
        node_belongs_to_site(graph.nodes[iri], site_id, graph=graph) for iri in alias_iris
    )


def _registry_equipment_id(site: str, equipment_uri: str, fallback: str) -> str:
    if site and equipment_uri:
        return derive_equipment_id(site, equipment_uri)
    return fallback


def _utc_z_stamp(created_at: datetime | None = None) -> str:
    value = created_at or datetime.now(tz=UTC)
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def fault_link_rows_from_report(
    report: RCAReport,
    graph: TopologyGraph,
    *,
    site_id: str | None = None,
    model_hash: str | None = None,
    max_candidates_per_trace: int = 3,
    created_at: datetime | None = None,
) -> list[RcaFaultLinkRow]:
    """Emit additive link rows; does not mutate or remove underlying fault evidence."""
    stamp = _utc_z_stamp(created_at)
    rows: list[RcaFaultLinkRow] = []
    for trace in report.traces:
        row_site = trace.symptom_site or site_id or ""
        if site_id and row_site and row_site != site_id:
            continue
        if not row_site:
            continue
        symptom_node = _resolve_for_partition(graph, trace.symptom_equipment, row_site)
        if symptom_node is None and _identifier_known_foreign(
            graph, trace.symptom_equipment, row_site
        ):
            continue
        symptom_uri = symptom_node.iri if symptom_node else trace.symptom_equipment
        symptom_registry_id = (
            _registry_equipment_id(row_site, symptom_uri, trace.symptom_equipment)
            if symptom_node
            else trace.symptom_equipment
        )
        for rank, cand in enumerate(trace.candidates[:max_candidates_per_trace], 1):
            if not _iri_in_partition(graph, cand.equipment_iri, row_site):
                continue
            root_node = _resolve_for_partition(graph, cand.equipment_id, row_site)
            iri_known = bool(cand.equipment_iri) and cand.equipment_iri in graph.nodes
            if root_node is None and not iri_known:
                if _identifier_known_foreign(graph, cand.equipment_id, row_site):
                    continue
            root_uri = cand.equipment_iri or (root_node.iri if root_node else cand.equipment_id)
            if cand.equipment_iri and not _iri_in_partition(graph, root_uri, row_site):
                continue
            root_registry_id = (
                _registry_equipment_id(row_site, root_uri, cand.equipment_id)
                if (cand.equipment_iri or root_node)
                else cand.equipment_id
            )
            lid = _link_id(
                row_site,
                (
                    symptom_uri,
                    trace.symptom_rule,
                    trace.symptom_start or "",
                    trace.symptom_end or "",
                    root_uri,
                    cand.rule_id,
                    str(rank),
                ),
            )
            rows.append(
                RcaFaultLinkRow(
                    site_id=row_site,
                    link_id=lid,
                    symptom_equipment_uri=symptom_uri,
                    symptom_equipment_id=symptom_registry_id,
                    symptom_rule_id=trace.symptom_rule,
                    symptom_window_start=trace.symptom_start,
                    symptom_window_end=trace.symptom_end,
                    root_equipment_uri=root_uri,
                    root_equipment_id=root_registry_id,
                    root_rule_id=cand.rule_id,
                    candidate_rank=rank,
                    confidence=cand.confidence,
                    share=cand.share,
                    precedence=cand.precedence,
                    topology_source=cand.topology_source,
                    inferred=cand.inferred,
                    cause_chain_json=json.dumps(list(cand.cause_chain), separators=(",", ":")),
                    relations_json=json.dumps(list(cand.relations), separators=(",", ":")),
                    model_hash=model_hash,
                    created_at=stamp,
                )
            )
    return rows


def link_rows_as_dicts(rows: Sequence[RcaFaultLinkRow]) -> list[dict[str, Any]]:
    return [asdict(r) for r in rows]


def _fault_evidence_snapshot(fault: FaultEvidence) -> tuple[Any, ...]:
    return (
        fault.site_id,
        fault.equipment_id,
        fault.rule_id,
        fault.status,
        fault.start,
        fault.end,
        fault.p_real,
        fault.p_false_positive,
        fault.p_tuning,
        fault.confidence_label,
        fault.is_data_quality,
        fault.reason,
    )


def assert_faults_preserved(before: Sequence[FaultEvidence], after: Sequence[FaultEvidence]) -> None:
    """Guardrail: RCA linking must not drop or rewrite fault episodes."""
    from collections import Counter

    before_counts = Counter(_fault_evidence_snapshot(f) for f in before)
    after_counts = Counter(_fault_evidence_snapshot(f) for f in after)
    missing_or_changed = {snap: before_counts[snap] - after_counts.get(snap, 0) for snap in before_counts}
    missing_or_changed = {k: v for k, v in missing_or_changed.items() if v > 0}
    if missing_or_changed:
        raise AssertionError(
            f"RCA must preserve all fault rows without rewrite; missing or altered episodes: {missing_or_changed!r}"
        )
