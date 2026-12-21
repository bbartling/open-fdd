"""Track B consumer integration cases (#2119)."""
from __future__ import annotations

from open_fdd.conformance import validate_bundle
from open_fdd.conformance.bundle import BUNDLE_DIR
from open_fdd.conformance.consumer_integration import CASE_IDS, run_consumer_integration_cases
from open_fdd.conformance.generic_guard import scan_bundle_tree
from open_fdd.conformance.rdf_reference import validate_rdf_reference
from open_fdd.conformance.bundle import load_manifest, load_oracle, load_reference_dataset


def test_generic_guard_clean():
    assert scan_bundle_tree(BUNDLE_DIR) == []


def test_rdf_reference_contract():
    assert validate_rdf_reference(BUNDLE_DIR) == []


def test_all_seven_consumer_cases_pass():
    m = load_manifest()
    ds = load_reference_dataset()
    oracle = load_oracle()["rules"]
    results = run_consumer_integration_cases(BUNDLE_DIR, site_id=m["site_id"], pilot_ds=ds, oracle_rules=oracle)
    assert list(results.keys()) == list(CASE_IDS)
    failed = {k: v for k, v in results.items() if v}
    assert not failed, failed


def test_validate_bundle_includes_consumer_and_rdf():
    report = validate_bundle(require_engines=["duckdb"])
    assert report.rdf_errors == []
    assert report.generic_guard_errors == []
    assert all(not v for v in report.consumer_case_failures.values())
