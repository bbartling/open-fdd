"""Post-rule mechanical upstream fault linkage (#2032), layer 2.

Rules and their SQL stay unchanged. After fault timelines exist, walk equipment feeders
(223P ``s223:connectedTo`` / connection topology, Brick ``brick:feeds`` / ``brick:isFedBy``,
and Haystack ``airRef`` / ``chilledWaterRef`` / ``hotWaterRef`` from an NF model or Turtle export)
from downstream toward upstream. When a downstream fault interval overlaps an active upstream
fault interval on a feeder, the downstream result gets ``upstream_cause`` naming the upstream
equipment, optional subject point, and rule id. Fault hours and timelines are not modified.

Open on #2032: ranked multi-hop cause chains and upstream faults that start slightly before the
downstream window. Equipment/point binding and sidecar rules are normative in #2076
(``sql/fdd/input_contract.json``). NF plugin surfacing is out of scope for the portable core (#1834).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from open_fdd.correlation import _islands, iso_epoch
from open_fdd.rca.graph import TopologyGraph, load_graph
from open_fdd.run_proof import ProofNode, nodes_from_graph, nodes_from_model, spec

LINK_COLUMNS = (
    "downstream_equipment_id",
    "downstream_rule_id",
    "downstream_series_id",
    "upstream_equipment_id",
    "upstream_rule_id",
    "upstream_series_id",
    "overlap_start",
    "overlap_end",
)


def intervals_from_timeline(rule_id: str, rows: Sequence[Mapping[str, Any]], equipment_id: str | None = None) -> list[dict[str, Any]]:
    """Confirmed timeline samples -> half-open fault intervals (same shape as layer 1)."""
    from open_fdd.correlation import intervals_from_timeline as _layer1

    return _layer1(rule_id, rows, equipment_id=equipment_id)


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> tuple[float, float] | None:
    start = max(a_start, b_start)
    end = min(a_end, b_end)
    if end > start:
        return start, end
    return None


def _index_nodes(nodes: Sequence[ProofNode]) -> dict[str, ProofNode]:
    out: dict[str, ProofNode] = {}
    for node in nodes:
        out.setdefault(node.id, node)
        for alias in node.aliases:
            out.setdefault(alias, node)
    return out


def _equip_sites(nodes: Sequence[ProofNode]) -> dict[str, frozenset[str]]:
    out: dict[str, set[str]] = {}
    for node in nodes:
        for key in (node.id, *node.aliases):
            out.setdefault(key, set()).add(node.site)
    return {k: frozenset(v) for k, v in out.items()}


def _interval_site(
    equipment_id: str,
    equip_sites: Mapping[str, frozenset[str]],
    *,
    site_id: str | None,
) -> str | None:
    sites = equip_sites.get(equipment_id, frozenset())
    if not sites:
        return site_id
    if len(sites) == 1:
        return next(iter(sites))
    if site_id and site_id in sites:
        return site_id
    return None


def _find_target(target: str, node: ProofNode, by_id: Mapping[str, ProofNode], site_nodes: Sequence[ProofNode]) -> ProofNode | None:
    from open_fdd.run_proof import _ref_id

    t = _ref_id(target)
    if not t:
        return None
    hits = [n for n in site_nodes if n is not node and t in n.names()]
    if len(hits) == 1:
        return hits[0]
    direct = by_id.get(t)
    if direct is not None and direct is not node:
        return direct
    return None


def direct_feeders(
    node: ProofNode,
    nodes: Sequence[ProofNode],
    contract: Mapping[str, Any],
    *,
    assume_single_feeder: bool = True,
) -> list[str]:
    """Equipment ids that directly feed ``node`` (one hop), mirroring run-proof feeder resolution."""
    from open_fdd.run_proof import _ref_id

    site_nodes = [n for n in nodes if n.site == node.site]
    pool = [n for n in site_nodes if n is not node]
    by_id = _index_nodes(nodes)
    feeder_ids: list[str] = []
    for ref in contract["feeders"]["refs"]:
        target = node.refs.get(ref, "")
        hit = _find_target(target, node, by_id, site_nodes) if target else None
        if hit is not None:
            feeder_ids.append(hit.id)
    for target in node.is_fed_by:
        hit = _find_target(target, node, by_id, site_nodes)
        if hit is not None:
            feeder_ids.append(hit.id)
    mine = node.names()
    for feeder in pool:
        if mine & {_ref_id(x) for x in feeder.feeds}:
            feeder_ids.append(feeder.id)
    if assume_single_feeder and "vav" in node.kinds and not node.refs.get("airRef"):
        ahus = [n for n in site_nodes if "ahu" in n.kinds]
        if len(ahus) == 1:
            feeder_ids.append(ahus[0].id)
    return list(dict.fromkeys(feeder_ids))


def ancestor_feeders(
    equipment_id: str,
    nodes: Sequence[ProofNode],
    contract: Mapping[str, Any],
    *,
    site_id: str | None = None,
    max_hops: int = 16,
    assume_single_feeder: bool = True,
) -> list[tuple[str, int]]:
    """Transitive upstream equipment ids with hop counts (shortest path first)."""
    by_id = _index_nodes(nodes)
    start = by_id.get(equipment_id)
    if start is None:
        return []
    if site_id and start.site and start.site != site_id:
        return []
    best: dict[str, int] = {start.id: 0}
    out: list[tuple[str, int]] = []
    queue: deque[tuple[str, int]] = deque([(start.id, 0)])
    while queue:
        cur_id, hop = queue.popleft()
        if hop != best.get(cur_id):
            continue
        cur = by_id.get(cur_id)
        if cur is None:
            continue
        for feeder_id in direct_feeders(cur, nodes, contract, assume_single_feeder=assume_single_feeder):
            new_hop = hop + 1
            if new_hop > max_hops or new_hop >= best.get(feeder_id, max_hops + 1):
                continue
            if feeder_id not in best:
                best[feeder_id] = new_hop
                out.append((feeder_id, new_hop))
                queue.append((feeder_id, new_hop))
    out.sort(key=lambda item: (item[1], item[0]))
    return out


def _equipment_ancestors_from_graph(
    graph: TopologyGraph,
    equipment_id: str,
    *,
    site_id: str | None = None,
    max_hops: int = 16,
) -> list[tuple[str, int]]:
    tr = graph.traverse_upstream(equipment_id, site_id=site_id, max_hops=max_hops)
    if tr.target is None:
        return []
    out: list[tuple[str, int]] = []
    for hop in tr.ancestors:
        if hop.inferred or hop.node.is_point:
            continue
        out.append((hop.node.node_id, hop.hop))
    return out


def link_intervals(
    intervals: Sequence[Mapping[str, Any]],
    *,
    graph: TopologyGraph | None = None,
    proof_nodes: Sequence[ProofNode] | None = None,
    contract: Mapping[str, Any] | None = None,
    site_id: str | None = None,
    assume_single_feeder: bool = True,
    max_hops: int = 16,
) -> list[dict[str, Any]]:
    """Link downstream fault intervals to overlapping upstream faults on feeder equipment."""
    if graph is None and proof_nodes is None:
        return []
    contract = contract or spec()
    islands = _islands(intervals)
    equip_sites = _equip_sites(proof_nodes) if proof_nodes else {}
    by_equip: dict[str, list[dict[str, Any]]] = {}
    by_site_equip: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in islands:
        equip = str(row["equipment_id"])
        by_equip.setdefault(equip, []).append(row)
        row_site = _interval_site(equip, equip_sites, site_id=site_id)
        if row_site:
            by_site_equip.setdefault((row_site, equip), []).append(row)

    links: list[dict[str, Any]] = []

    def upstream_of(equip_id: str) -> list[tuple[str, int]]:
        ancestors: list[tuple[str, int]] = []
        if proof_nodes is not None:
            ancestors.extend(
                ancestor_feeders(
                    equip_id,
                    proof_nodes,
                    contract,
                    site_id=site_id,
                    max_hops=max_hops,
                    assume_single_feeder=assume_single_feeder,
                )
            )
        if graph is not None:
            seen = {a[0] for a in ancestors}
            for equip, hop in _equipment_ancestors_from_graph(graph, equip_id, site_id=site_id, max_hops=max_hops):
                if equip not in seen:
                    ancestors.append((equip, hop))
                    seen.add(equip)
        ancestors.sort(key=lambda item: (item[1], item[0]))
        return ancestors

    for symptom in islands:
        symptom_equip = str(symptom["equipment_id"])
        symptom_site = _interval_site(symptom_equip, equip_sites, site_id=site_id)
        if site_id and symptom_site != site_id:
            continue
        if proof_nodes and equip_sites and symptom_site is None:
            continue
        symptom_rule = str(symptom["rule_id"])
        symptom_series = str(symptom.get("series_id") or "")
        upstream_pool_key = (symptom_site, symptom_equip) if symptom_site and by_site_equip else None
        for upstream_equip, _hop in upstream_of(symptom_equip):
            if upstream_equip == symptom_equip:
                continue
            if upstream_pool_key is not None and symptom_site is not None:
                upstream_rows = by_site_equip.get((symptom_site, upstream_equip), ())
            else:
                upstream_rows = by_equip.get(upstream_equip, ())
            for upstream in upstream_rows:
                ov = _overlap(
                    float(symptom["ts_start"]),
                    float(symptom["ts_end"]),
                    float(upstream["ts_start"]),
                    float(upstream["ts_end"]),
                )
                if ov is None:
                    continue
                links.append(
                    {
                        "downstream_equipment_id": symptom_equip,
                        "downstream_rule_id": symptom_rule,
                        "downstream_series_id": symptom_series,
                        "upstream_equipment_id": upstream_equip,
                        "upstream_rule_id": str(upstream["rule_id"]),
                        "upstream_series_id": str(upstream.get("series_id") or ""),
                        "overlap_start": ov[0],
                        "overlap_end": ov[1],
                    }
                )
    return sort_links(links)


def sort_links(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    def key(row: Mapping[str, Any]):
        return (
            str(row["downstream_equipment_id"]),
            str(row["downstream_rule_id"]),
            str(row["downstream_series_id"]),
            str(row["upstream_equipment_id"]),
            str(row["upstream_rule_id"]),
            str(row["upstream_series_id"]),
            float(row["overlap_start"]),
            float(row["overlap_end"]),
        )

    return [dict(row) for row in sorted(rows, key=key)]


def upstream_cause_payload(links: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """API object for one downstream result, or None when no feeder overlap exists."""
    if not links:
        return None
    causes: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in links:
        key = (
            str(row["upstream_equipment_id"]),
            str(row["upstream_rule_id"]),
            str(row["upstream_series_id"] or ""),
        )
        start, end = iso_epoch(row["overlap_start"]), iso_epoch(row["overlap_end"])
        prev = causes.get(key)
        entry = {
            "equipment_id": key[0],
            "rule_id": key[1],
            "subject_point_id": key[2] or None,
            "overlap_start": start,
            "overlap_end": end,
        }
        if prev is None:
            causes[key] = entry
        else:
            if start < prev["overlap_start"]:
                prev["overlap_start"] = start
            if end > prev["overlap_end"]:
                prev["overlap_end"] = end
    ordered = sorted(causes.values(), key=lambda c: (c["equipment_id"], c["rule_id"], c["subject_point_id"] or ""))
    return {"kind": "mechanical_upstream", "causes": ordered}


def annotate_results(results: Sequence[Mapping[str, Any]], links: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Copy each result and attach ``upstream_cause`` when a feeder fault overlaps. Fault fields stay unchanged."""
    by_key: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in links:
        key = (
            str(row["downstream_equipment_id"]),
            str(row["downstream_rule_id"]),
            str(row["downstream_series_id"] or ""),
        )
        by_key.setdefault(key, []).append(dict(row))
    out: list[dict[str, Any]] = []
    for result in results:
        copied = dict(result)
        copied.pop("upstream_cause", None)
        series = result.get("subject_point_id") or result.get("series_id") or ""
        payload = upstream_cause_payload(
            by_key.get(
                (
                    str(result.get("equipment_id") or ""),
                    str(result.get("rule_id") or ""),
                    str(series),
                ),
                [],
            )
        )
        if payload:
            copied["upstream_cause"] = payload
        out.append(copied)
    return out


def apply_upstream_cause(
    results: Sequence[Mapping[str, Any]],
    intervals: Sequence[Mapping[str, Any]],
    topology: Any | None = None,
    catalog: Mapping[str, Any] | None = None,
    *,
    site_id: str | None = None,
    assume_single_feeder: bool = True,
) -> list[dict[str, Any]]:
    """Optional post-rule step: link fault intervals through feeder topology, then annotate results.

    When ``topology`` is ``None``, no links are computed and any stale ``upstream_cause`` on a result is cleared.
    Pass an RDF/Turtle source, :class:`~rdflib.Graph`, :class:`~open_fdd.rca.graph.TopologyGraph`, or an NF model dict.
    """
    if topology is None:
        links: list[dict[str, Any]] = []
    elif isinstance(topology, Mapping) and "equips" in topology:
        links = link_from_model(
            intervals,
            topology,
            catalog,
            site_id=site_id,
            assume_single_feeder=assume_single_feeder,
        )
    else:
        links = link_from_rdf(
            intervals,
            topology,
            catalog,
            site_id=site_id,
            assume_single_feeder=assume_single_feeder,
        )
    return annotate_results(results, links)


def proof_nodes_from_rdf(source: Any, catalog: Mapping[str, Any] | None = None) -> list[ProofNode]:
    """Build :class:`ProofNode` list from Turtle text/path, rdflib graph, or :class:`TopologyGraph`."""
    from rdflib import Graph

    if isinstance(source, TopologyGraph):
        if source.rdflib_graph is None:
            return []
        return nodes_from_graph(source.rdflib_graph, catalog)
    if isinstance(source, Graph):
        return nodes_from_graph(source, catalog)
    graph = load_graph(source)
    if graph.rdflib_graph is None:
        return []
    return nodes_from_graph(graph.rdflib_graph, catalog)


def link_from_model(
    intervals: Sequence[Mapping[str, Any]],
    model: Any,
    catalog: Mapping[str, Any] | None = None,
    *,
    site_id: str | None = None,
    assume_single_feeder: bool = True,
) -> list[dict[str, Any]]:
    """Link intervals using Haystack feeder refs from an NF ``Model`` or ``{equips, points}`` dict."""
    if isinstance(model, Mapping) and "equips" in model:
        from types import SimpleNamespace

        model = SimpleNamespace(equips=model["equips"], points=model.get("points") or [])
    nodes = nodes_from_model(model, catalog)
    return link_intervals(
        intervals,
        proof_nodes=nodes,
        contract=spec(catalog),
        site_id=site_id,
        assume_single_feeder=assume_single_feeder,
    )


def link_from_rdf(
    intervals: Sequence[Mapping[str, Any]],
    source: Any,
    catalog: Mapping[str, Any] | None = None,
    *,
    site_id: str | None = None,
    assume_single_feeder: bool = True,
) -> list[dict[str, Any]]:
    """Link intervals using 223P/Brick topology from RDF."""
    graph = load_graph(source)
    nodes = proof_nodes_from_rdf(graph, catalog)
    return link_intervals(
        intervals,
        graph=graph,
        proof_nodes=nodes,
        contract=spec(catalog),
        site_id=site_id,
        assume_single_feeder=assume_single_feeder,
    )
