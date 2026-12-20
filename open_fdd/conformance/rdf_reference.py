"""RDF reference graph checks (223P primary, Brick bridges) — read-only, no JSON building-model layer."""
from __future__ import annotations

from pathlib import Path

REQUIRED_TERMS = (
    "s223:Chiller",
    "s223:AirHandlingUnit",
    "s223:SingleDuctTerminal",
    "brick:isFedBy",
    "qudt:unit",
    "unit:DEG_C",
    "ref:hasTimeseriesId",
    "ofdd:normalizedMedium",
    "ofdd:bindingScope",
    "ofdd:topologyProvenance",
)


def validate_rdf_reference(bundle_dir: Path) -> list[str]:
    path = bundle_dir / "rdf_reference" / "generic-site.ttl"
    if not path.is_file():
        return ["missing rdf_reference/generic-site.ttl"]
    text = path.read_text(encoding="utf-8")
    problems: list[str] = []
    for term in REQUIRED_TERMS:
        if term not in text:
            problems.append(f"RDF reference missing {term}")
    if "http://data.ashrae.org/standard223#NewTerm" in text:
        problems.append("must not mint new s223: terms")
    if 'ofdd:normalizedMedium ""' in text:
        problems.append("topology medium must be non-empty when present")
    if "manual-building-model.json" in text.lower():
        problems.append("manual JSON building-model reference is forbidden")
    # Provenance + unit conversion metadata must be explicit in Open-FDD namespace only.
    if "ofdd:sitePartitionKey" not in text:
        problems.append("missing site partition provenance (ofdd:sitePartitionKey)")
    return problems
