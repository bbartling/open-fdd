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


def model_content_hash(model: Path | Any, shape_paths: Sequence[Path]) -> str:
    """Digest of the triples being ingested plus the shape files (stable across blank-node ids and file layout)."""
    from rdflib.compare import to_isomorphic

    h = hashlib.sha256(str(to_isomorphic(load_graph(model)).graph_digest()).encode())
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
