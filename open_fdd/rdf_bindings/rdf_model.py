"""RDF-derived equipment typing (223P primary, Brick overlay) for ingest (#2016)."""
from __future__ import annotations

from pathlib import Path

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


def equipment_class_from_model(model_path: Path, equipment_uri: str) -> str:
    from rdflib import Graph, URIRef

    g = Graph().parse(model_path, format="turtle")
    equip = URIRef(equipment_uri)
    for tag in g.objects(equip, URIRef(f"{PH}hasTag")):
        local = str(tag).rsplit("/", 1)[-1].rsplit("#", 1)[-1]
        if local in HAYSTACK_TAG_TO_S223:
            return HAYSTACK_TAG_TO_S223[local]
    return f"{S223_NS}Equipment"


def collect_equipment_rows(
    model_path: Path,
    *,
    site_id: str,
    focus_iris: set[str],
    labels: dict[str, str],
    model_hash: str,
    synced_at,
) -> list[dict]:
    rows = []
    for focus in sorted(focus_iris):
        rows.append(
            {
                "site_id": site_id,
                "equipment_uri": focus,
                "equipment_id": derive_equipment_id(site_id, focus),
                "equipment_class": equipment_class_from_model(model_path, focus),
                "label": labels.get(focus),
                "model_hash": model_hash,
                "synced_at": synced_at,
            }
        )
    return rows
