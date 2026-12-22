"""Load and validate the 22-analytic RDF consumer metadata contract."""
from __future__ import annotations

import json
from importlib import resources
from typing import Any


def _read_json(name: str) -> dict[str, Any]:
    text = resources.files("open_fdd.rdf_analytics.contract").joinpath(name).read_text(encoding="utf-8")
    return json.loads(text)


def load_analytics_metadata() -> dict[str, Any]:
    return _read_json("analytics_rdf_metadata.json")


def load_design_param_catalog() -> dict[str, Any]:
    return _read_json("design_param_catalog.json")


def validate_metadata_document(doc: dict[str, Any] | None = None) -> list[str]:
    """Lightweight structural validation (no external jsonschema dependency in hot path)."""
    doc = doc if doc is not None else load_analytics_metadata()
    errors: list[str] = []
    if doc.get("gate0_core_version", 0) < 6:
        errors.append("gate0_core_version must be >= 6")
    analytics = doc.get("analytics")
    if not isinstance(analytics, dict):
        return errors + ["analytics must be an object"]
    catalog = {k for k in load_design_param_catalog().get("params", {})}
    for key, row in analytics.items():
        if not isinstance(row, dict):
            errors.append(f"{key}: row must be object")
            continue
        for field in ("computation_id", "base_sql"):
            if not row.get(field):
                errors.append(f"{key}: missing {field}")
        try:
            from open_fdd.rdf_bindings.ingest import gate0_computation_id
        except ImportError:
            gate0_computation_id = None  # type: ignore[misc, assignment]
        if gate0_computation_id is not None and key in ("economizer_metrics",):
            expected = gate0_computation_id(key)
            if row.get("computation_id") != expected:
                errors.append(f"{key}: computation_id must match gate0_schema ({expected!r})")
        if key == "economizer_metrics" and row.get("catalog_rule_id") != "ECONOMIZER-METRICS":
            errors.append("economizer_metrics: catalog_rule_id must be ECONOMIZER-METRICS")
        for pref in row.get("design_params") or []:
            pname = pref.get("param_name")
            if pname and pname not in catalog:
                errors.append(f"{key}: unknown design param {pname!r}")
    return errors


def analytics_stems() -> frozenset[str]:
    return frozenset(load_analytics_metadata()["analytics"].keys())
