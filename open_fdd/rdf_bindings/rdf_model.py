"""RDF-derived equipment typing (223P primary, Brick overlay) for ingest (#2016)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Sequence

from open_fdd.rdf_bindings.subject import derive_equipment_id

S223_NS = "http://data.ashrae.org/standard223#"
PH = "https://project-haystack.org/def/ph/4.0.0#"
PHIOT = "https://project-haystack.org/def/phIoT/4.0.0#"

# Primary 223P equipment class from Haystack equip tags (Brick bridges in topology only).
HAYSTACK_TAG_TO_S223: dict[str, str] = {
    "ahu": f"{S223_NS}AirHandlingUnit",
    "vav": f"{S223_NS}SingleDuctTerminal",
    "chiller": f"{S223_NS}Chiller",
}


def load_graph(model: Path | Any):
    """Parsed rdflib graph for a Turtle path; an already parsed graph passes through."""
    from rdflib import Graph

    return model if isinstance(model, Graph) else Graph().parse(model, format="turtle")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _graph_digest(graph: Any) -> str:
    """Digest of the triples that ignores blank-node ids and order.

    Blank nodes are named by what they connect to, refined until no more of them can be told apart. That is close to
    linear on building models, where rdflib's exact canonicalization is quadratic in the number of points.
    """
    from rdflib import BNode

    triples = list(graph)
    names = {node: "" for triple in triples for node in triple if isinstance(node, BNode)}

    def name(node: Any) -> str:
        return f"_:{names[node]}" if node in names else node.n3()

    groups = 0
    while names and groups < len(set(names.values())):
        groups = len(set(names.values()))
        edges: dict[Any, list[str]] = {node: [] for node in names}
        for s, p, o in triples:
            if s in names:
                edges[s].append(f"> {p.n3()} {name(o)}")
            if o in names:
                edges[o].append(f"< {p.n3()} {name(s)}")
        names = {node: _digest("\n".join([names[node], *sorted(lines)])) for node, lines in edges.items()}
    return _digest("\n".join(sorted(f"{name(s)} {p.n3()} {name(o)}" for s, p, o in triples)))


def model_content_hash(model: Path | Any, shape_paths: Sequence[Path]) -> str:
    """Digest of the triples being ingested plus the shape files (stable across blank-node ids and file layout)."""
    h = hashlib.sha256(_graph_digest(load_graph(model)).encode())
    for path in sorted(shape_paths, key=lambda p: p.name):
        h.update(path.name.encode())
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def equipment_class_from_model(model: Path | Any, equipment_uri: str) -> str:
    from rdflib import URIRef

    g = load_graph(model)
    equip = URIRef(equipment_uri)
    for tag in g.objects(equip, URIRef(f"{PH}hasTag")):
        local = str(tag).rsplit("/", 1)[-1].rsplit("#", 1)[-1]
        if local in HAYSTACK_TAG_TO_S223:
            return HAYSTACK_TAG_TO_S223[local]
    return f"{S223_NS}Equipment"


def collect_equipment_rows(
    model: Path | Any,
    *,
    site_id: str,
    focus_iris: set[str],
    labels: dict[str, str],
    model_hash: str,
    synced_at,
) -> list[dict]:
    graph = load_graph(model)
    rows = []
    for focus in sorted(focus_iris):
        rows.append(
            {
                "site_id": site_id,
                "equipment_uri": focus,
                "equipment_id": derive_equipment_id(site_id, focus),
                "equipment_class": equipment_class_from_model(graph, focus),
                "label": labels.get(focus),
                "model_hash": model_hash,
                "synced_at": synced_at,
            }
        )
    return rows
