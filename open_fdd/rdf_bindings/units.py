"""QUDT unit evidence from RDF and SI conversion for bindings (#2118)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from open_fdd.binding.units import FACTORS
from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rdf_bindings import reason_codes as rc
from open_fdd.rdf_bindings.rdf_model import load_graph

QUDT = "http://qudt.org/schema/qudt/"
UNIT = "http://qudt.org/vocab/unit/"

# Roles whose scratch contract uses NUM: no QUDT evidence required (boolean / enum / fraction).
_DIMENSIONLESS_SI_TARGETS = frozenset({"NUM", "boolean"})

# Contract SI unit -> accepted QUDT source unit -> (scale, offset); ``value_si = value * scale + offset``.
# Imperial factors come from the one canonical table (open_fdd/data/unit_factors.json).
_CONVERSIONS: dict[str, dict[str, tuple[float, float]]] = {
    "DEG_C": {"DEG_C": (1.0, 0.0), "DEG_F": (5.0 / 9.0, -32.0 * 5.0 / 9.0), "K": (1.0, -273.15)},
    "PA": {
        "PA": (1.0, 0.0),
        "KiloPA": (1000.0, 0.0),
        "MilliBAR": (100.0, 0.0),
        "BAR": (100000.0, 0.0),
        "IN_H2O": (FACTORS["pa_per_in_wc"], 0.0),
        "PSI": (FACTORS["pa_per_psi"], 0.0),
    },
    "L-PER-SEC": {
        "L-PER-SEC": (1.0, 0.0),
        "L-PER-MIN": (1.0 / 60.0, 0.0),
        "M3-PER-SEC": (1000.0, 0.0),
        "M3-PER-HR": (1000.0 / 3600.0, 0.0),
        "FT3-PER-MIN": (FACTORS["lps_per_cfm"], 0.0),
        "GAL_US-PER-MIN": (FACTORS["lps_per_gpm"], 0.0),
    },
    "KiloW": {
        "KiloW": (1.0, 0.0),
        "W": (0.001, 0.0),
        "MegaW": (1000.0, 0.0),
        "HP": (FACTORS["kw_per_hp"], 0.0),
        "TON_FG": (FACTORS["kw_per_ton"], 0.0),
        "BTU_IT-PER-HR": (FACTORS["kw_per_btuh"], 0.0),
        "KiloBTU_IT-PER-HR": (1000.0 * FACTORS["kw_per_btuh"], 0.0),
    },
    "KiloW-HR": {
        "KiloW-HR": (1.0, 0.0),
        "W-HR": (0.001, 0.0),
        "MegaW-HR": (1000.0, 0.0),
        "KiloBTU_IT": (FACTORS["kwh_per_kbtu"], 0.0),
        "MegaBTU_IT": (FACTORS["kwh_per_mmbtu"], 0.0),
        "THERM_US": (FACTORS["kwh_per_therm"], 0.0),
    },
    "A": {"A": (1.0, 0.0), "MilliA": (0.001, 0.0)},
    "PPM": {"PPM": (1.0, 0.0)},
    "PERCENT": {"PERCENT": (1.0, 0.0), "FRACTION": (100.0, 0.0)},
    "PERCENT_RH": {"PERCENT_RH": (1.0, 0.0), "PERCENT": (1.0, 0.0), "FRACTION": (100.0, 0.0)},
}


@dataclass(frozen=True)
class UnitEvidence:
    source_unit_uri: str | None
    target_si_unit: str
    si_scale: float
    si_offset: float
    valid: bool
    reason_code: str | None = None


def point_unit_map(model: Path | Any) -> dict[str, frozenset[str]]:
    """Normalized point IRI -> distinct ``qudt:hasUnit`` object IRIs on the graph (path or parsed graph)."""
    from rdflib import URIRef

    g = load_graph(model)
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
    src = next(iter(units)) if len(units) == 1 else None
    factors = _CONVERSIONS.get(target_si_unit, {}).get(src[len(UNIT):]) if src and src.startswith(UNIT) else None
    if factors is None:
        return UnitEvidence(src, target_si_unit, 1.0, 0.0, False, rc.UNIT_MISSING_OR_INVALID)
    return UnitEvidence(src, target_si_unit, *factors, True)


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
