"""RDF analytics consumer metadata (JSON contract)."""

from open_fdd.rdf_analytics.contract.loader import (
    analytics_stems,
    load_analytics_metadata,
    load_design_param_catalog,
    validate_metadata_document,
)

__all__ = [
    "analytics_stems",
    "load_analytics_metadata",
    "load_design_param_catalog",
    "validate_metadata_document",
]
