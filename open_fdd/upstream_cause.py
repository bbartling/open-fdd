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

from open_fdd.correlation import iso_epoch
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


def _fault_islands(intervals: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Merge fault spans like :func:`~open_fdd.correlation._islands`, preserving optional ``site_id``."""
    groups: dict[tuple[str, str, str, str, str], list[tuple[float, float]]] = {}
    for row in intervals:
        start, end = float(row["ts_start"]), float(row["ts_end"])
        if not (end > start):
            continue
        site = str(row.get("site_id") or "")
        key = (
            str(row["equipment_id"]),
            str(row["rule_id"]),
            str(row.get("series_id") or ""),
            str(row.get("sensor_role") or ""),
            site,
        )
        groups.setdefault(key, []).append((start, end))
    islands: list[dict[str, Any]] = []
    for (equip, rule, series, role, site), spans in groups.items():
        spans.sort()
        cur_s, cur_e = spans[0]
        merged: list[tuple[float, float]] = []
        for start, end in spans[1:]:
            if start > cur_e:
                merged.append((cur_s, cur_e))
                cur_s, cur_e = start, end
            else:
                cur_e = max(cur_e, end)
        merged.append((cur_s, cur_e))
        for start, end in merged:
            item = {
                "equipment_id": equip,
                "rule_id": rule,
                "series_id": series,
                "sensor_role": role,
                "ts_start": start,
                "ts_end": end,
            }
            if site:
                item["site_id"] = site
            islands.append(item)
    return islands


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> tuple[float, float] | None:
    start = max(a_start, b_start)
    end = min(a_end, b_end)
    if end > start:
        return start, end
    return None


def _equip_sites(nodes: Sequence[ProofNode]) -> dict[str, frozenset[str]]:
    out: dict[str, set[str]] = {}
    for node in nodes:
        for key in node.names():
            out.setdefault(key, set()).add(node.site)
    return {k: frozenset(v) for k, v in out.items()}


def _node_at_site(site: str, equipment_id: str, nodes: Sequence[ProofNode]) -> ProofNode | None:
    hits = [n for n in nodes if n.site == site and equipment_id in n.names()]
    if len(hits) == 1:
        return hits[0]
    return None


def _resolve_row_site_graph(row: Mapping[str, Any], graph: TopologyGraph, *, site_id: str | None) -> str | None:
    explicit = row.get("site_id")
    if explicit is not None and str(explicit) != "":
        return str(explicit)
    equip = str(row["equipment_id"])
    node = graph.resolve_node(equip, site_id=site_id)
    if node is not None and node.site_id:
        return node.site_id
    return site_id


def _resolve_row_site(
    row: Mapping[str, Any],
    equip_sites: Mapping[str, frozenset[str]],
) -> str | None:
    """Site for a fault interval row, or ``None`` when equipment id is ambiguous across sites."""
    equip = str(row["equipment_id"])
    sites = equip_sites.get(equip, frozenset())
    explicit = row.get("site_id")
    if explicit is not None and str(explicit) != "":
        site = str(explicit)
        if sites and site not in sites:
            return None
        return site
    if len(sites) == 1:
        return next(iter(sites))
    return None


def _find_target(target: str, node: ProofNode, site_nodes: Sequence[ProofNode]) -> ProofNode | None:
    from open_fdd.run_proof import _ref_id

    t = _ref_id(target)
    if not t:
        return None
    hits = [n for n in site_nodes if n is not node and t in n.names()]
    if len(hits) == 1:
        return hits[0]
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
    feeder_ids: list[str] = []
    for ref in contract["feeders"]["refs"]:
        target = node.refs.get(ref, "")
        hit = _find_target(target, node, site_nodes) if target else None
        if hit is not None:
            feeder_ids.append(hit.id)
    for target in node.is_fed_by:
        hit = _find_target(target, node, site_nodes)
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
    site: str,
    nodes: Sequence[ProofNode],
    contract: Mapping[str, Any],
    *,
    max_hops: int = 16,
    assume_single_feeder: bool = True,
) -> list[tuple[str, int]]:
    """Transitive upstream equipment ids with hop counts (shortest path first), within one site."""
    start = _node_at_site(site, equipment_id, nodes)
    if start is None:
        return []
    best: dict[tuple[str, str], int] = {(start.site, start.id): 0}
    out: list[tuple[str, int]] = []
    queue: deque[tuple[ProofNode, int]] = deque([(start, 0)])
    while queue:
        cur, hop = queue.popleft()
        key = (cur.site, cur.id)
        if hop != best.get(key):
            continue
        for feeder_id in direct_feeders(cur, nodes, contract, assume_single_feeder=assume_single_feeder):
            feeder = _node_at_site(cur.site, feeder_id, nodes)
            if feeder is None:
                continue
            fkey = (feeder.site, feeder.id)
            new_hop = hop + 1
            if new_hop > max_hops or new_hop >= best.get(fkey, max_hops + 1):
                continue
            if fkey not in best:
                best[fkey] = new_hop
                out.append((feeder_id, new_hop))
                queue.append((feeder, new_hop))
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
    islands = _fault_islands(intervals)
    equip_sites = _equip_sites(proof_nodes) if proof_nodes else {}
    by_equip: dict[str, list[dict[str, Any]]] = {}
    by_site_equip: dict[tuple[str, str], list[dict[str, Any]]] = {}
    scoped_islands: list[tuple[dict[str, Any], str | None]] = []
    for row in islands:
        equip = str(row["equipment_id"])
        by_equip.setdefault(equip, []).append(row)
        if proof_nodes and equip_sites:
            row_site = _resolve_row_site(row, equip_sites)
        elif graph is not None:
            row_site = _resolve_row_site_graph(row, graph, site_id=site_id)
        else:
            row_site = _resolve_row_site(row, equip_sites) if equip_sites else site_id
        scoped_islands.append((row, row_site))
        if row_site:
            by_site_equip.setdefault((row_site, equip), []).append(row)

    links: list[dict[str, Any]] = []

    def upstream_of(equip_id: str, at_site: str | None) -> list[tuple[str, int]]:
        ancestors: list[tuple[str, int]] = []
        if proof_nodes is not None and at_site:
            ancestors.extend(
                ancestor_feeders(
                    equip_id,
                    at_site,
                    proof_nodes,
                    contract,
                    max_hops=max_hops,
                    assume_single_feeder=assume_single_feeder,
                )
            )
        if graph is not None:
            seen = {a[0] for a in ancestors}
            for equip, hop in _equipment_ancestors_from_graph(graph, equip_id, site_id=at_site or site_id, max_hops=max_hops):
                if equip not in seen:
                    ancestors.append((equip, hop))
                    seen.add(equip)
        ancestors.sort(key=lambda item: (item[1], item[0]))
        return ancestors

    for symptom, symptom_site in scoped_islands:
        if symptom_site is None:
            continue
        if site_id and symptom_site != site_id:
            continue
        symptom_equip = str(symptom["equipment_id"])
        symptom_rule = str(symptom["rule_id"])
        symptom_series = str(symptom.get("series_id") or "")
        for upstream_equip, _hop in upstream_of(symptom_equip, symptom_site):
            if upstream_equip == symptom_equip:
                continue
            if (symptom_site, upstream_equip) in by_site_equip:
                upstream_rows = by_site_equip[(symptom_site, upstream_equip)]
            else:
                upstream_rows = by_equip.get(upstream_equip, ()) if not equip_sites else ()
            for upstream in upstream_rows:
                upstream_site = _resolve_row_site(upstream, equip_sites) if equip_sites else symptom_site
                if upstream_site is not None and upstream_site != symptom_site:
                    continue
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
                        "downstream_site": symptom_site,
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


def _result_site(result: Mapping[str, Any], default_site_id: str | None) -> str:
    raw = result.get("site_id")
    if raw is not None and str(raw) != "":
        return str(raw)
    return str(default_site_id or "")


def _links_for_result(
    result: Mapping[str, Any],
    links: Sequence[Mapping[str, Any]],
    *,
    site_id: str | None = None,
) -> list[dict[str, Any]]:
    series = str(result.get("subject_point_id") or result.get("series_id") or "")
    equip = str(result.get("equipment_id") or "")
    rule = str(result.get("rule_id") or "")
    pool = [
        dict(row)
        for row in links
        if str(row["downstream_equipment_id"]) == equip
        and str(row["downstream_rule_id"]) == rule
        and str(row.get("downstream_series_id") or "") == series
    ]
    if not pool:
        return []
    res_site = _result_site(result, None)
    if res_site:
        return [row for row in pool if str(row.get("downstream_site") or "") == res_site]
    site_values = {str(row.get("downstream_site") or "") for row in pool}
    site_values.discard("")
    if len(site_values) > 1:
        return []
    if site_id:
        return [row for row in pool if str(row.get("downstream_site") or "") in ("", site_id)]
    if len(site_values) == 1:
        only_site = next(iter(site_values))
        return [row for row in pool if str(row.get("downstream_site") or "") in ("", only_site)]
    return pool


def annotate_results(
    results: Sequence[Mapping[str, Any]],
    links: Sequence[Mapping[str, Any]],
    *,
    site_id: str | None = None,
) -> list[dict[str, Any]]:
    """Copy each result and attach ``upstream_cause`` when a feeder fault overlaps. Fault fields stay unchanged."""
    out: list[dict[str, Any]] = []
    for result in results:
        copied = dict(result)
        copied.pop("upstream_cause", None)
        payload = upstream_cause_payload(_links_for_result(result, links, site_id=site_id))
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
    return annotate_results(results, links, site_id=site_id)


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
