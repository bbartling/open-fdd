"""QUDT unit evidence from RDF and SI conversion for bindings (#2118)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from open_fdd.rdf_bindings import reason_codes as rc

QUDT = "http://qudt.org/schema/qudt/"
UNIT = "http://qudt.org/vocab/unit/"

# Pilot subset; full closure uses QUDT at production ingest.
_KNOWN_SI: dict[str, tuple[str, float, float]] = {
    f"{UNIT}DEG_C": ("DEG_C", 1.0, 0.0),
    f"{UNIT}DEG_F": ("DEG_C", 5.0 / 9.0, -32.0 * 5.0 / 9.0),
    f"{UNIT}PA": ("PA", 1.0, 0.0),
    f"{UNIT}IN_H2O": ("PA", 249.0889, 0.0),
}


@dataclass(frozen=True)
class UnitEvidence:
    source_unit_uri: str | None
    target_si_unit: str
    si_scale: float
    si_offset: float
    valid: bool
    reason_code: str | None = None


def point_unit_map(model_path: Path) -> dict[str, str]:
    """Point IRI -> QUDT unit IRI (if declared on graph)."""
    from rdflib import Graph, URIRef

    g = Graph().parse(model_path, format="turtle")
    has_unit = URIRef(f"{QUDT}hasUnit")
    out: dict[str, str] = {}
    for point, unit in g.subject_objects(has_unit):
        if isinstance(point, URIRef) and isinstance(unit, URIRef):
            out[str(point)] = str(unit)
            if str(point).startswith("<"):
                out[str(point).strip("<>")] = str(unit)
    return out


def resolve_unit_for_role(
    point_uri: str | None,
    role: str,
    *,
    target_si_unit: str,
    unit_by_point: dict[str, str],
) -> UnitEvidence:
    if not point_uri:
        return UnitEvidence(None, target_si_unit, 1.0, 0.0, True)
    src = unit_by_point.get(point_uri)
    if not src:
        return UnitEvidence(None, target_si_unit, 1.0, 0.0, True)
    spec = _KNOWN_SI.get(src)
    if not spec:
        return UnitEvidence(
            src,
            target_si_unit,
            1.0,
            0.0,
            False,
            rc.UNIT_MISSING_OR_INVALID,
        )
    tgt, scale, offset = spec
    if tgt != target_si_unit:
        return UnitEvidence(
            src,
            target_si_unit,
            1.0,
            0.0,
            False,
            rc.UNIT_MISSING_OR_INVALID,
        )
    return UnitEvidence(src, tgt, scale, offset, True)
