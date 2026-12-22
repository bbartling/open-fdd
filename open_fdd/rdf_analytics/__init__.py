"""RDF-driven engineering analytics (Open-FDD 5.2, issue #2117).

Consumer metadata and pilot implementations that read Gate 0 ``fdd.rdf_*`` tables without
changing the shipped ``sql/analytics`` templates.
"""

from open_fdd.rdf_analytics.contract import load_analytics_metadata, validate_metadata_document

__all__ = ["load_analytics_metadata", "validate_metadata_document"]
