"""Immutable ``subject_id`` derivation (#2118 Gate 0 v2 §4)."""
from __future__ import annotations

import hashlib

from open_fdd.rdf_bindings.constants import (
    EQUIPMENT_ID_PREFIX,
    EQUIPMENT_SUBJECT_SENTINEL,
    SUBJECT_ID_PREFIX,
)


def derive_equipment_id(site_id: str, equipment_uri: str) -> str:
    """Stable per-site equipment key; never assume ``equipment_uri`` is globally unique."""
    material = f"{site_id}|{equipment_uri}".encode("utf-8")
    digest = hashlib.sha256(material).hexdigest()[:32].lower()
    return f"{EQUIPMENT_ID_PREFIX}{digest}"


def derive_subject_id(site_id: str, external_ref_id: str | None) -> str:
    """Stable sensor subject key; equipment-level rows use ``''``."""
    if not external_ref_id:
        return EQUIPMENT_SUBJECT_SENTINEL
    material = f"{site_id}|{external_ref_id}".encode("utf-8")
    digest = hashlib.sha256(material).hexdigest()[:32].lower()
    return f"{SUBJECT_ID_PREFIX}{digest}"
