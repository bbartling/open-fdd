"""Track B qualification guards for #2117 (generic synthetic, RDF authority, identities)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from open_fdd.rdf_analytics.contract.loader import load_analytics_metadata, load_design_param_catalog
from open_fdd.rdf_analytics.qudt import si_linear_from_unit_uri

ROOT = Path(__file__).resolve().parents[2]
RDF_ANALYTICS = ROOT / "open_fdd" / "rdf_analytics"
SQL_RDF = ROOT / "sql" / "rdf_analytics"

FORBIDDEN = re.compile(
    r"(bbartling|normalframework|liberty|\bacme\b|tenant[-_]?name|nf-open-fdd)",
    re.I,
)


def test_rdf_analytics_tree_has_no_private_identifiers():
    paths = list(RDF_ANALYTICS.rglob("*")) + list(SQL_RDF.rglob("*")) + list(
        (ROOT / "tests" / "rdf_analytics").rglob("*")
    )
    offenders: list[str] = []
    for path in paths:
        if path.name == "test_track_b_qualification.py":
            continue
        if not path.is_file() or path.suffix not in {".py", ".sql", ".json", ".yml", ".md"}:
            continue
        text = path.read_text(encoding="utf-8")
        if FORBIDDEN.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_metadata_is_consumer_contract_not_building_model():
    doc = load_analytics_metadata()
    assert "_doc" in doc
    assert "not a building model" in doc["_doc"].lower()
    assert "fdd.rdf_" in doc["_doc"]
    for row in doc["analytics"].values():
        assert "rdf_tables" in row and row["rdf_tables"]
        assert "base_sql" in row


def test_design_param_catalog_uses_open_standards_namespace():
    catalog = load_design_param_catalog()
    assert catalog["namespace"] == "https://open-fdd.org/ns/5.2#"
    for name, row in catalog["params"].items():
        assert row.get("ofdd_property", "").startswith("ofdd:")
        assert name.islower() or "_" in name


def test_qudt_provenance_rejects_invalid_unit_dimensions():
    with pytest.raises(ValueError, match="UNIT_MISSING_OR_INVALID"):
        si_linear_from_unit_uri("unit:DEG_F", target_si_unit="KiloW")


def test_pilot_sql_authored_line_budget():
    pilot_dir = SQL_RDF / "pilot"
    for path in sorted(pilot_dir.glob("*.sql")):
        count = len(path.read_text(encoding="utf-8").splitlines())
        assert 10 <= count <= 20, f"{path.name}: {count} lines"


def test_roles_manifest_json_has_no_instance_topology():
    """Consumer metadata must not embed Haystack/instance graphs."""
    raw = (RDF_ANALYTICS / "contract" / "analytics_rdf_metadata.json").read_text(encoding="utf-8")
    doc = json.loads(raw)
    blob = json.dumps(doc)
    assert "equipRef" not in blob
    assert "siteRef" not in blob
