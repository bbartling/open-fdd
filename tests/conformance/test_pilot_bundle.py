"""Pilot conformance bundle: integrity, export round-trip, multi-engine oracle match (#2119)."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.conformance import load_manifest, validate_bundle, verify_integrity
from open_fdd.conformance.bundle import BUNDLE_DIR, load_oracle, load_reference_dataset

ROOT = Path(__file__).resolve().parents[2]
_EXPORT = ROOT / "scripts" / "conformance" / "export_pilot_bundle.py"


def _export_module():
    spec = importlib.util.spec_from_file_location("export_conformance", _EXPORT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_shipped_pilot_bundle_integrity():
    assert verify_integrity(BUNDLE_DIR) == []


def test_reference_dataset_matches_manifest():
    m = load_manifest()
    ds = load_reference_dataset()
    assert ds.content_hash() == m["dataset"]["content_hash"]
    assert m["bundle_version"] == 2
    assert m["site_id"] == "conf-generic-site-alpha"
    assert "FC1" in m["pilot_computations"]


def test_export_check_round_trip(tmp_path):
    mod = _export_module()
    out = tmp_path / "pilot"
    mod.write_bundle(mod.build_bundle(), out)
    assert mod.verify_bundle_integrity(out) == []


@pytest.mark.parametrize("require_datafusion", [False, True])
def test_pilot_oracle_multi_engine(require_datafusion):
    pytest.importorskip("datafusion")
    require = ["duckdb", "datafusion"] if require_datafusion else ["duckdb"]
    report = validate_bundle(require_engines=require)
    assert report.ok, report.summary()
    assert report.engines.get("duckdb") == "match"
    if require_datafusion:
        assert report.engines.get("datafusion") == "match"


def test_negative_control_must_fail():
    pytest.importorskip("datafusion")
    report = validate_bundle(require_engines=["duckdb"], negative_control=True)
    assert not report.ok
    assert "duckdb" in report.rule_mismatches


def test_cli_validate_exit_zero():
    cmd = [
        sys.executable,
        "-m",
        "open_fdd.conformance.cli",
        "validate",
        "--engines",
        "duckdb",
        "--require",
        "duckdb",
    ]
    subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True)
