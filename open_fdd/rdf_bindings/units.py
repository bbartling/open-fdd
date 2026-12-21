"""QUDT unit evidence from RDF and SI conversion for bindings (#2118)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rdf_bindings import reason_codes as rc

QUDT = "http://qudt.org/schema/qudt/"
UNIT = "http://qudt.org/vocab/unit/"

# Roles whose scratch contract uses NUM: no QUDT evidence required (boolean / enum / fraction).
_DIMENSIONLESS_SI_TARGETS = frozenset({"NUM", "boolean"})

# Pilot subset; full closure uses QUDT at production ingest.
_KNOWN_SI: dict[str, tuple[str, float, float]] = {
    f"{UNIT}DEG_C": ("DEG_C", 1.0, 0.0),
    f"{UNIT}DEG_F": ("DEG_C", 5.0 / 9.0, -32.0 * 5.0 / 9.0),
    f"{UNIT}PA": ("PA", 1.0, 0.0),
    f"{UNIT}IN_H2O": ("PA", 249.0889, 0.0),
    f"{UNIT}PERCENT": ("PERCENT", 1.0, 0.0),
}


@dataclass(frozen=True)
class UnitEvidence:
    source_unit_uri: str | None
    target_si_unit: str
    si_scale: float
    si_offset: float
    valid: bool
    reason_code: str | None = None


def point_unit_map(model_path: Path) -> dict[str, frozenset[str]]:
    """Normalized point IRI -> distinct ``qudt:hasUnit`` object IRIs on the graph."""
    from rdflib import Graph, URIRef

    g = Graph().parse(model_path, format="turtle")
    has_unit = URIRef(f"{QUDT}hasUnit")
    acc: dict[str, set[str]] = {}
    for point, unit in g.subject_objects(has_unit):
        if isinstance(point, URIRef) and isinstance(unit, URIRef):
            iri = sm.normalize_iri(str(point))
            acc.setdefault(iri, set()).add(str(unit))
    return {iri: frozenset(units) for iri, units in acc.items()}


def _units_for_point(point_uri: str, unit_by_point: Mapping[str, frozenset[str]]) -> frozenset[str]:
    lookup = sm.normalize_iri(point_uri)
    return unit_by_point.get(lookup) or unit_by_point.get(point_uri) or frozenset()


def _evidence_from_unit_set(units: frozenset[str], target_si_unit: str) -> UnitEvidence:
    if not units:
        return UnitEvidence(
            None,
            target_si_unit,
            1.0,
            0.0,
            False,
            rc.UNIT_MISSING_OR_INVALID,
        )
    if len(units) > 1:
        return UnitEvidence(
            None,
            target_si_unit,
            1.0,
            0.0,
            False,
            rc.UNIT_MISSING_OR_INVALID,
        )
    src = next(iter(units))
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


def convert_value_to_si(value: float, evidence: UnitEvidence) -> float:
    """Apply binding metadata once: ``value_si = value * si_scale + si_offset``."""
    return value * evidence.si_scale + evidence.si_offset


def _requires_unit_evidence(target_si_unit: str) -> bool:
    return target_si_unit not in _DIMENSIONLESS_SI_TARGETS


def resolve_unit_for_role(
    point_uri: str | None,
    role: str,
    *,
    target_si_unit: str,
    unit_by_point: Mapping[str, frozenset[str]],
) -> UnitEvidence:
    if not point_uri:
        return UnitEvidence(None, target_si_unit, 1.0, 0.0, True)
    units = _units_for_point(point_uri, unit_by_point)
    if not _requires_unit_evidence(target_si_unit):
        src = next(iter(units), None) if len(units) <= 1 else None
        return UnitEvidence(
            src,
            target_si_unit,
            1.0,
            0.0,
            len(units) <= 1,
            None if len(units) <= 1 else rc.UNIT_MISSING_OR_INVALID,
        )
    return _evidence_from_unit_set(units, target_si_unit)


def binding_row_unit_valid(row: Mapping[str, Any]) -> bool:
    """Whether stored binding metadata still reflects valid unit evidence."""
    point_uri = row.get("point_uri")
    if not point_uri:
        return False
    if "unit_evidence_valid" in row:
        return bool(row["unit_evidence_valid"])
    role = str(row.get("role") or "")
    tgt = str(row.get("target_si_unit") or "NUM")
    src = row.get("source_unit_uri")
    lookup = sm.normalize_iri(str(point_uri))
    unit_map: dict[str, frozenset[str]] = (
        {lookup: frozenset({str(src)})} if src else {}
    )
    return resolve_unit_for_role(
        str(point_uri),
        role,
        target_si_unit=tgt,
        unit_by_point=unit_map,
    ).valid
