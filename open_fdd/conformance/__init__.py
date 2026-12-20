"""Engine-neutral conformance bundle loader and multi-engine validator (#2119)."""

from open_fdd.conformance.bundle import BUNDLE_DIR, load_manifest, load_oracle, load_reference_dataset, verify_integrity
from open_fdd.conformance.consumer_integration import CASE_IDS, run_consumer_integration_cases
from open_fdd.conformance.validate import ValidationReport, validate_bundle

__all__ = [
    "BUNDLE_DIR",
    "CASE_IDS",
    "ValidationReport",
    "load_manifest",
    "load_oracle",
    "load_reference_dataset",
    "run_consumer_integration_cases",
    "validate_bundle",
    "verify_integrity",
]
