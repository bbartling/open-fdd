"""Topology edge normalization (#2118 v2 medium PK)."""
from __future__ import annotations

from open_fdd.rdf_bindings.constants import TOPOLOGY_MEDIUM_UNSPECIFIED


def normalize_topology_medium(medium: str | None) -> str:
    if medium is None or str(medium).strip() == "":
        return TOPOLOGY_MEDIUM_UNSPECIFIED
    return str(medium)
