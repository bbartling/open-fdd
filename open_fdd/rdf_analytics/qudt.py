"""QUDT linear SI conversion helpers for RDF ingest tests (single-pass scale + offset)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SiLinear:
    target_unit: str
    scale: float
    offset: float = 0.0

    def to_si(self, value: float) -> float:
        return value * self.scale + self.offset


# Pinned conversion factors for pilot fixtures (matches Gate 0 worked examples).
_UNIT_MAP: dict[str, SiLinear] = {
    "unit:DEG_C": SiLinear("DEG_C", 1.0),
    "unit:DEG_F": SiLinear("DEG_C", 5.0 / 9.0, -32.0 * 5.0 / 9.0),
    "unit:L-PER-SEC": SiLinear("L-PER-SEC", 1.0),
    "unit:FT3-PER-MIN": SiLinear("L-PER-SEC", 0.471947443),
    "unit:KiloW": SiLinear("KiloW", 1.0),
    "unit:W": SiLinear("KiloW", 0.001),
    "unit:PA": SiLinear("PA", 1.0),
    "unit:IN_H2O": SiLinear("PA", 249.08891),
    "unit:NUM": SiLinear("NUM", 1.0),
}


def si_linear_from_unit_uri(unit_uri: str, *, target_si_unit: str) -> SiLinear:
    mapped = _UNIT_MAP.get(unit_uri)
    if mapped is None:
        raise ValueError(f"UNIT_MISSING_OR_INVALID: no QUDT mapping for {unit_uri!r}")
    if mapped.target_unit != target_si_unit:
        raise ValueError(
            f"UNIT_MISSING_OR_INVALID: {unit_uri!r} targets {mapped.target_unit}, expected {target_si_unit}"
        )
    return mapped
