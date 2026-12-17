"""Engine-neutral integration helpers for external hosts (bind → scratch → run)."""

from open_fdd.integration.reference import (BUNDLE_DIR, bind_layer, dataset_from_canonical, golden_rules,
                                            load_reference_dataset, manifest)

__all__ = ["BUNDLE_DIR", "bind_layer", "dataset_from_canonical", "golden_rules", "load_reference_dataset", "manifest"]
