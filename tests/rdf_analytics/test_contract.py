"""RDF analytics metadata contract (#2117)."""
from __future__ import annotations

import json
from pathlib import Path

from open_fdd.rdf_analytics.contract.loader import (
    analytics_stems,
    load_analytics_metadata,
    validate_metadata_document,
)

ROOT = Path(__file__).resolve().parents[2]
ROLES_MANIFEST = ROOT / "sql" / "analytics" / "roles.json"


def test_metadata_covers_all_22_shipped_analytics():
    manifest = json.loads(ROLES_MANIFEST.read_text(encoding="utf-8"))
    shipped = set(manifest["files"])
    meta = analytics_stems()
    assert shipped == meta


def test_metadata_document_validates():
    assert validate_metadata_document() == []


def test_pilot_entries_reference_existing_sql_files():
    doc = load_analytics_metadata()
    for key, row in doc["analytics"].items():
        pilot = row.get("pilot_sql")
        if not pilot:
            continue
        path = ROOT / pilot
        assert path.is_file(), f"{key}: missing pilot_sql file {pilot}"
