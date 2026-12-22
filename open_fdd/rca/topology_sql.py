"""Load Gate 0 ``fdd.rdf_topology_edges`` / ``fdd.rdf_equipment`` into a :class:`~open_fdd.rca.graph.TopologyGraph`."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from open_fdd.rdf_bindings.subject import derive_equipment_id
from open_fdd.rdf_bindings.topology import normalize_topology_medium
from open_fdd.rca.graph import GraphNode, TopologyGraph, UpstreamEdge, _local_id, _norm_token
from open_fdd.ontology_audit.terms import split_iri

RELATION_PREDICATE = {
    "feeds": "brick:feeds",
    "serves": "s223:serves",
    "contains": "s223:contains",
    "meters": "brick:meters",
    "controls": "s223:controls",
}

SOURCE_ROOT_CLASSES = frozenset(
    {
        "chiller",
        "boiler",
        "plant",
        "coolingtower",
        "cooling_tower",
    }
)


@dataclass(frozen=True)
class RdfEquipmentRow:
    site_id: str
    equipment_uri: str
    equipment_id: str
    equipment_class: str = ""
    label: str = ""


@dataclass(frozen=True)
class RdfTopologyEdgeRow:
    site_id: str
    upstream_uri: str
    downstream_uri: str
    relation: str
    medium: str
    hop_source: str


def _predicate_for_edge(row: RdfTopologyEdgeRow) -> str:
    if row.hop_source == "s223_connection":
        return "s223:connectsTo"
    if row.hop_source == "brick_feeds":
        return "brick:feeds"
    return RELATION_PREDICATE.get(row.relation, "brick:feeds")


def _is_source_root(class_iri: str) -> bool:
    if not class_iri:
        return False
    tok = _norm_token(split_iri(class_iri)[1])
    return tok in SOURCE_ROOT_CLASSES


def _authoritative_site_tokens(node: GraphNode) -> set[str]:
    """Site partition ids from RDF / Gate 0 (not equipment labels, URIs, or equipment ids)."""
    tokens = {node.site_id, *node.site_ids}
    if node.site_iri:
        tokens.add(_local_id(node.site_iri))
    return {t for t in tokens if t}


def _site_canonical_tokens(node: GraphNode) -> set[str]:
    tokens = {node.site_id}
    if node.site_iri:
        tokens.add(_local_id(node.site_iri))
    return {t for t in tokens if t}


def _site_explicit_alias_tokens(node: GraphNode) -> set[str]:
    canon = _site_canonical_tokens(node)
    return {a for a in node.site_ids if a and a not in canon}


def _inherited_site_partitions(
    graph: TopologyGraph,
    node: GraphNode,
    *,
    _seen: frozenset[str] | None = None,
) -> tuple[set[str], set[str]]:
    """Canonical and explicit alias site tokens inherited from upstream feeders."""
    seen = set(_seen or ())
    if node.iri in seen:
        return set(), set()
    seen.add(node.iri)
    owner_canon: list[set[str]] = []
    owner_alias: list[set[str]] = []
    for edge in graph.upstream_edges.get(node.iri, ()):
        parent = graph.nodes.get(edge.upstream_iri)
        if parent is None or parent.iri in seen:
            continue
        if _authoritative_site_tokens(parent):
            owner_canon.append(_site_canonical_tokens(parent))
            owner_alias.append(_site_explicit_alias_tokens(parent))
        else:
            canon, aliases = _inherited_site_partitions(graph, parent, _seen=frozenset(seen))
            if canon:
                owner_canon.append(canon)
            if aliases:
                owner_alias.append(aliases)
    if not owner_canon:
        return set(), set()
    canon = set.intersection(*owner_canon)
    aliases = set.intersection(*owner_alias) if owner_alias else set()
    return canon, aliases


def node_belongs_to_site(
    node: GraphNode,
    site_id: str,
    *,
    graph: TopologyGraph | None = None,
) -> bool:
    """Partition membership: exact Gate 0 site keys, Haystack alias fold on ``site_ids``, then inherited RDF site."""
    if not site_id:
        return True
    direct = _authoritative_site_tokens(node)
    if site_id in direct:
        return True
    for alias in node.site_ids:
        if alias and alias != node.site_id and site_id.lower() == alias.lower():
            return True
    if direct:
        return False
    if graph is not None:
        canon, aliases = _inherited_site_partitions(graph, node)
        if site_id in canon or site_id in aliases:
            return True
        for alias in aliases:
            if alias and site_id.lower() == alias.lower():
                return True
    return False


def _emit_registry_site_id(
    node: GraphNode,
    requested_site: str,
    *,
    graph: TopologyGraph | None = None,
) -> str:
    if requested_site and node_belongs_to_site(node, requested_site, graph=graph):
        return requested_site
    return node.site_id or requested_site or ""


def ambiguous_equipment_uris(
    equipment_rows: Sequence[RdfEquipmentRow],
    edge_rows: Sequence[RdfTopologyEdgeRow],
) -> dict[str, frozenset[str]]:
    """Map equipment_uri → site_ids when the same URI appears under more than one site."""
    by_uri: dict[str, set[str]] = {}
    for row in equipment_rows:
        by_uri.setdefault(row.equipment_uri, set()).add(row.site_id)
    for row in edge_rows:
        by_uri.setdefault(row.upstream_uri, set()).add(row.site_id)
        by_uri.setdefault(row.downstream_uri, set()).add(row.site_id)
    return {uri: frozenset(sites) for uri, sites in by_uri.items() if len(sites) > 1}


def topology_graph_from_tables(
    equipment_rows: Sequence[RdfEquipmentRow],
    edge_rows: Sequence[RdfTopologyEdgeRow],
    *,
    site_id: str | None = None,
) -> TopologyGraph:
    """Build a traversable graph from materialized Gate 0 SQL rows (pilot path for #2032)."""
    if site_id is None:
        ambiguous = ambiguous_equipment_uris(equipment_rows, edge_rows)
        if ambiguous:
            sample = ", ".join(f"{uri!r}→{sorted(sites)}" for uri, sites in list(ambiguous.items())[:3])
            raise ValueError(
                "topology_graph_from_tables: Gate 0 keys (site_id, equipment_uri) but "
                "TopologyGraph nodes key on URI alone; pass site_id= to build one partition, "
                f"or deduplicate URIs across sites. Ambiguous: {sample}"
            )

    nodes: dict[str, GraphNode] = {}
    edges: dict[str, list[UpstreamEdge]] = {}

    def ensure_node(uri: str, *, site: str, equip_id: str = "", label: str = "", equip_class: str = "") -> None:
        if uri in nodes:
            existing = nodes[uri]
            if existing.site_id and site and existing.site_id != site:
                raise ValueError(
                    f"topology_graph_from_tables: URI {uri!r} already bound to site {existing.site_id!r}, "
                    f"cannot add site {site!r}"
                )
            if equip_id and existing.node_id != equip_id:
                raise ValueError(
                    f"topology_graph_from_tables: URI {uri!r} maps to equipment_id {existing.node_id!r}, "
                    f"conflicts with {equip_id!r} for site {site!r}"
                )
            return
        node_id = equip_id or _local_id(uri)
        display = label or node_id
        local_name = _local_id(uri)
        aliases = tuple({node_id, display, uri, equip_id, local_name} - {""})
        nodes[uri] = GraphNode(
            iri=uri,
            node_id=node_id,
            label=display,
            site_id=site,
            site_iri="",
            equip_types=(equip_class,) if equip_class else (),
            tags=(),
            is_source_root=_is_source_root(equip_class),
            is_point=False,
            aliases=aliases,
            site_ids=(site,),
        )

    for row in equipment_rows:
        if site_id and row.site_id != site_id:
            continue
        ensure_node(
            row.equipment_uri,
            site=row.site_id,
            equip_id=row.equipment_id,
            label=row.label,
            equip_class=row.equipment_class,
        )

    for row in edge_rows:
        if site_id and row.site_id != site_id:
            continue
        for uri in (row.upstream_uri, row.downstream_uri):
            ensure_node(uri, site=row.site_id)
        up_node = nodes.get(row.upstream_uri)
        down_node = nodes.get(row.downstream_uri)
        if up_node and down_node and up_node.site_id and down_node.site_id and up_node.site_id != down_node.site_id:
            raise ValueError(
                f"topology_graph_from_tables: cross-site edge {row.upstream_uri!r} → {row.downstream_uri!r} "
                f"({up_node.site_id!r} vs {down_node.site_id!r})"
            )
        predicate = _predicate_for_edge(row)
        edge = UpstreamEdge(
            upstream_iri=row.upstream_uri,
            downstream_iri=row.downstream_uri,
            predicate=predicate,
        )
        edges.setdefault(row.downstream_uri, []).append(edge)

    return TopologyGraph(nodes=nodes, upstream_edges=edges)


def _table_name(schema: str | None, table: str) -> str:
    return f"{schema}.{table}" if schema else table


def _gate0_topology_rows_from_sql(
    fetchall,
    *,
    equipment_table: str,
    edges_table: str,
    site_id: str | None,
) -> tuple[list[RdfEquipmentRow], list[RdfTopologyEdgeRow]]:
    eq_sql = (
        f"SELECT site_id, equipment_uri, equipment_id, equipment_class, label FROM {equipment_table}"
    )
    edge_sql = (
        f"SELECT site_id, upstream_uri, downstream_uri, relation, medium, hop_source "
        f"FROM {edges_table}"
    )
    params: list[Any] = []
    if site_id:
        eq_sql += " WHERE site_id = ?"
        edge_sql += " WHERE site_id = ?"
        params = [site_id]

    equipment = [
        RdfEquipmentRow(
            site_id=r[0],
            equipment_uri=r[1],
            equipment_id=r[2],
            equipment_class=r[3] or "",
            label=r[4] or "",
        )
        for r in fetchall(eq_sql, params)
    ]
    edge_rows = [
        RdfTopologyEdgeRow(
            site_id=r[0],
            upstream_uri=r[1],
            downstream_uri=r[2],
            relation=r[3],
            medium=normalize_topology_medium(r[4]),
            hop_source=r[5],
        )
        for r in fetchall(edge_sql, params)
    ]
    return equipment, edge_rows


def load_topology_sqlite(
    conn: sqlite3.Connection,
    *,
    site_id: str | None = None,
    edges_table: str = "rdf_topology_edges",
    equipment_table: str = "rdf_equipment",
    schema: str | None = None,
) -> TopologyGraph:
    """Read ``fdd.rdf_*`` pilot tables from SQLite (in-memory or DuckDB-exported)."""
    eq_tbl = _table_name(schema, equipment_table)
    edge_tbl = _table_name(schema, edges_table)

    def fetchall(sql: str, params: Sequence[Any]) -> list[Any]:
        return list(conn.execute(sql, params).fetchall())

    equipment, edge_rows = _gate0_topology_rows_from_sql(
        fetchall,
        equipment_table=eq_tbl,
        edges_table=edge_tbl,
        site_id=site_id,
    )
    return topology_graph_from_tables(equipment, edge_rows, site_id=site_id)


def load_topology_duckdb(
    con: Any,
    *,
    site_id: str | None = None,
    equipment_table: str = "fdd.rdf_equipment",
    edges_table: str = "fdd.rdf_topology_edges",
) -> TopologyGraph:
    """Read canonical Gate 0 ``fdd.rdf_*`` tables from an in-process DuckDB connection."""

    def fetchall(sql: str, params: Sequence[Any]) -> list[Any]:
        if params:
            return list(con.execute(sql, params).fetchall())
        return list(con.execute(sql).fetchall())

    con.execute("BEGIN TRANSACTION")
    try:
        equipment, edge_rows = _gate0_topology_rows_from_sql(
            fetchall,
            equipment_table=equipment_table,
            edges_table=edges_table,
            site_id=site_id,
        )
        return topology_graph_from_tables(equipment, edge_rows, site_id=site_id)
    finally:
        con.execute("ROLLBACK")


def topology_edges_from_graph(
    graph: TopologyGraph,
    site_id: str,
    *,
    hop_source: str = "s223_connection",
) -> list[RdfTopologyEdgeRow]:
    """Project modeled RDF edges into Gate 0 ``fdd.rdf_topology_edges`` rows (fixtures / tests)."""
    seen: set[tuple[str, str, str, str]] = set()
    rows: list[RdfTopologyEdgeRow] = []

    def append_edge(
        upstream_uri: str,
        downstream_uri: str,
        medium: str,
        *,
        relation: str = "feeds",
        hop: str | None = None,
    ) -> None:
        key = (upstream_uri, downstream_uri, relation, medium)
        if key in seen:
            return
        seen.add(key)
        rows.append(
            RdfTopologyEdgeRow(
                site_id=site_id,
                upstream_uri=upstream_uri,
                downstream_uri=downstream_uri,
                relation=relation,
                medium=medium,
                hop_source=hop or hop_source,
            )
        )

    for downstream, edge_list in graph.upstream_edges.items():
        down = graph.nodes.get(downstream)
        if down is None or down.is_point:
            continue
        for edge in edge_list:
            up = graph.nodes.get(edge.upstream_iri)
            if up is None or up.is_point or edge.inferred:
                continue
            if not node_belongs_to_site(up, site_id, graph=graph) or not node_belongs_to_site(
                down, site_id, graph=graph
            ):
                continue
            medium = normalize_topology_medium(None)
            pred = edge.predicate.lower()
            hop = "brick_feeds" if "brick" in pred else "s223_connection"
            append_edge(
                edge.upstream_iri,
                downstream,
                normalize_topology_medium(medium),
                hop=hop,
            )
            for zone_iri, members in graph.members.items():
                if downstream in members:
                    append_edge(
                        edge.upstream_iri,
                        zone_iri,
                        normalize_topology_medium(medium),
                        relation="serves",
                        hop=hop,
                    )
    return rows


SITE_ONLY_TYPES = frozenset({"site", "building"})


def _is_site_partition_node(node: GraphNode) -> bool:
    tokens = {_norm_token(split_iri(t)[1]) for t in node.equip_types}
    if tokens and tokens <= SITE_ONLY_TYPES:
        return True
    tag_tokens = {_norm_token(split_iri(t)[1]) for t in node.tags}
    return bool(tag_tokens <= SITE_ONLY_TYPES and not tokens - SITE_ONLY_TYPES)


def _is_connection_object(node: GraphNode) -> bool:
    tokens = {_norm_token(split_iri(t)[1]) for t in node.equip_types}
    return "connection" in tokens


def _is_ontology_document(node: GraphNode) -> bool:
    tokens = {_norm_token(split_iri(t)[1]) for t in node.equip_types}
    return "ontology" in tokens


def is_registry_equipment(node: GraphNode) -> bool:
    """Equipment identities kept in Gate 0 ``rdf_equipment`` (not sites, points, or Connection shells)."""
    if node.is_point or _is_site_partition_node(node) or _is_connection_object(node) or _is_ontology_document(node):
        return False
    return True


def equipment_rows_from_graph(graph: TopologyGraph, site_id: str = "") -> list[RdfEquipmentRow]:
    """Materialize Gate 0 equipment registry rows from an authoritative RDF graph."""
    rows: list[RdfEquipmentRow] = []
    for iri, node in sorted(graph.nodes.items()):
        if not is_registry_equipment(node):
            continue
        if site_id and not node_belongs_to_site(node, site_id, graph=graph):
            continue
        emit_site = _emit_registry_site_id(node, site_id, graph=graph)
        rows.append(
            RdfEquipmentRow(
                site_id=emit_site,
                equipment_uri=iri,
                equipment_id=derive_equipment_id(emit_site, iri),
                equipment_class=node.equip_types[0] if node.equip_types else "",
                label=node.label,
            )
        )
    return rows


def upsert_topology_sqlite(
    conn: sqlite3.Connection,
    equipment_rows: Sequence[RdfEquipmentRow],
    edge_rows: Sequence[RdfTopologyEdgeRow],
    *,
    schema: str | None = None,
) -> None:
    """Create pilot tables and load rows (SQLite test helper)."""
    eq_tbl = _table_name(schema, "rdf_equipment")
    edge_tbl = _table_name(schema, "rdf_topology_edges")
    conn.executescript(
        f"""
        CREATE TABLE IF NOT EXISTS {eq_tbl} (
            site_id TEXT NOT NULL,
            equipment_uri TEXT NOT NULL,
            equipment_id TEXT NOT NULL,
            equipment_class TEXT,
            label TEXT,
            PRIMARY KEY (site_id, equipment_uri)
        );
        CREATE TABLE IF NOT EXISTS {edge_tbl} (
            site_id TEXT NOT NULL,
            upstream_uri TEXT NOT NULL,
            downstream_uri TEXT NOT NULL,
            relation TEXT NOT NULL,
            medium TEXT NOT NULL,
            hop_source TEXT NOT NULL,
            PRIMARY KEY (site_id, upstream_uri, downstream_uri, relation, medium)
        );
        """
    )
    conn.executemany(
        f"INSERT OR REPLACE INTO {eq_tbl} VALUES (?,?,?,?,?)",
        [(r.site_id, r.equipment_uri, r.equipment_id, r.equipment_class, r.label) for r in equipment_rows],
    )
    conn.executemany(
        f"INSERT OR REPLACE INTO {edge_tbl} VALUES (?,?,?,?,?,?)",
        [
            (r.site_id, r.upstream_uri, r.downstream_uri, r.relation, r.medium, r.hop_source)
            for r in edge_rows
        ],
    )


def rows_from_mappings(
    equipment: Iterable[Mapping[str, Any]],
    edges: Iterable[Mapping[str, Any]],
) -> tuple[list[RdfEquipmentRow], list[RdfTopologyEdgeRow]]:
    """Parse JSON fixture payloads into typed rows."""
    eq_rows = [
        RdfEquipmentRow(
            site_id=str(item["site_id"]),
            equipment_uri=str(item["equipment_uri"]),
            equipment_id=str(item["equipment_id"]),
            equipment_class=str(item.get("equipment_class") or ""),
            label=str(item.get("label") or ""),
        )
        for item in equipment
    ]
    edge_rows = [
        RdfTopologyEdgeRow(
            site_id=str(item["site_id"]),
            upstream_uri=str(item["upstream_uri"]),
            downstream_uri=str(item["downstream_uri"]),
            relation=str(item["relation"]),
            medium=str(item.get("medium") or "other"),
            hop_source=str(item.get("hop_source") or "s223_connection"),
        )
        for item in edges
    ]
    return eq_rows, edge_rows
