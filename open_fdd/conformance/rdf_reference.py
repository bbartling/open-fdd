"""RDF reference graph checks (223P primary, Brick bridges) — read-only, no JSON building-model layer."""
from __future__ import annotations

from pathlib import Path

S223 = "http://data.ashrae.org/standard223#"
REF = "https://open-fdd.org/ns/ref#"
OFDD = "https://open-fdd.org/ns/5.2#"
BRICK = "https://brickschema.org/schema/Brick#"
QUDT = "http://qudt.org/schema/qudt/"
UNIT = "http://qudt.org/vocab/unit/"

REQUIRED_IRIS = (
    f"{S223}Chiller",
    f"{S223}AirHandlingUnit",
    f"{S223}SingleDuctTerminal",
    f"{S223}PhysicalSpace",
    f"{S223}Water-ChilledWater",
    f"{BRICK}isFedBy",
    f"{QUDT}unit",
    f"{UNIT}DEG_C",
    f"{REF}hasTimeseriesId",
    f"{OFDD}normalizedMedium",
    f"{OFDD}bindingScope",
    f"{OFDD}topologyProvenance",
)


def _graph_terms(path: Path) -> set[str]:
    from rdflib import Graph

    g = Graph()
    g.parse(path, format="turtle")
    terms: set[str] = set()
    for s, p, o in g:
        terms.add(str(s))
        terms.add(str(p))
        terms.add(str(o))
    return terms


def validate_rdf_reference(bundle_dir: Path) -> list[str]:
    path = bundle_dir / "rdf_reference" / "generic-site.ttl"
    if not path.is_file():
        return ["missing rdf_reference/generic-site.ttl"]
    text = path.read_text(encoding="utf-8")
    problems: list[str] = []
    try:
        terms = _graph_terms(path)
    except Exception as exc:  # noqa: BLE001
        return [f"RDF parse failed: {exc}"]
    for iri in REQUIRED_IRIS:
        if iri not in terms:
            problems.append(f"RDF reference missing resolved term {iri}")
    if f"{S223}NewTerm" in terms:
        problems.append("must not mint new s223: terms")
    if 'ofdd:normalizedMedium ""' in text:
        problems.append("topology medium must be non-empty when present")
    if "manual-building-model.json" in text.lower():
        problems.append("manual JSON building-model reference is forbidden")
    if f"{OFDD}sitePartitionKey" not in terms:
        problems.append("missing site partition provenance (ofdd:sitePartitionKey)")
    return problems
