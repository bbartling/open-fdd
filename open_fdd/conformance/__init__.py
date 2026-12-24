"""Engine-neutral conformance bundle loader and multi-engine validator (#2119)."""

from open_fdd.conformance.bundle import (
    BUNDLE_DIR,
    HASHED_PAYLOAD_FILES,
    load_manifest,
    load_oracle,
    load_reference_dataset,
    verify_integrity,
)
from open_fdd.conformance.validate import ValidationReport, validate_bundle

__all__ = [
    "BUNDLE_DIR",
    "HASHED_PAYLOAD_FILES",
    "ValidationReport",
    "load_manifest",
    "load_oracle",
    "load_reference_dataset",
    "validate_bundle",
    "verify_integrity",
    "CASE_IDS",
    "run_consumer_integration_cases",
]


def __getattr__(name: str):
    if name == "CASE_IDS":
        from open_fdd.conformance.consumer_integration import CASE_IDS

        return CASE_IDS
    if name == "run_consumer_integration_cases":
        from open_fdd.conformance.consumer_integration import run_consumer_integration_cases

        return run_consumer_integration_cases
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
