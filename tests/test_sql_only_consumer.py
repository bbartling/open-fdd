"""SQL-only consumer CI (#2119): bundle + wheel inventory without RDF."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.architecture.sql_only_consumer import (
    expected_analytics_ids,
    expected_fdd_rule_ids,
    verify_wheel_pack_inventory,
    wheel_pack_rule_ids,
)

ROOT = Path(__file__).resolve().parents[1]


def test_expected_inventory_counts():
    fdd = expected_fdd_rule_ids()
    an = expected_analytics_ids()
    assert len(fdd) == 92
    assert len(an) == 22
    assert len(wheel_pack_rule_ids()) == 92
    assert verify_wheel_pack_inventory() == []


def test_analytics_wheel_inventory_covers_leg():
    from open_fdd.architecture.sql_only_consumer import verify_analytics_leg_covers_wheel_inventory

    assert verify_analytics_leg_covers_wheel_inventory() == []


def test_standalone_negative_control_detects_optional_core(tmp_path):
    import importlib.util
    import zipfile

    spec = importlib.util.spec_from_file_location("build_rules_bundle", ROOT / "scripts" / "build_rules_bundle.py")
    bundle = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bundle)
    out = tmp_path / "dist"
    assert bundle.main(["--out", str(out)]) == 0
    unpacked = tmp_path / "u"
    unpacked.mkdir()
    with zipfile.ZipFile(next(out.glob("open-fdd-rules-*.zip"))) as zf:
        zf.extractall(unpacked)
    from open_fdd.architecture.sql_only_consumer import verify_standalone_negative_control

    assert verify_standalone_negative_control(unpacked) == []


def test_bundle_fc1_quickstart_smoke(tmp_path):
    import importlib.util
    import zipfile

    spec = importlib.util.spec_from_file_location("build_rules_bundle", ROOT / "scripts" / "build_rules_bundle.py")
    bundle = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bundle)
    out = tmp_path / "dist"
    assert bundle.main(["--out", str(out)]) == 0
    unpacked = tmp_path / "u"
    unpacked.mkdir()
    with zipfile.ZipFile(next(out.glob("open-fdd-rules-*.zip"))) as zf:
        zf.extractall(unpacked)
    from open_fdd.architecture.sql_only_consumer import run_bundle_fc1_quickstart_smoke

    assert run_bundle_fc1_quickstart_smoke(unpacked) == []


@pytest.mark.timeout(600)
def test_sql_only_consumer_full_inventory_subprocess():
    """Clean-process check: the Python matrix loads rdflib/shifty before this module runs."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_sql_only_consumer.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_check_script_inventory_exit_zero():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_sql_only_consumer.py"), "--inventory"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    doc = json.loads(proc.stdout)
    assert doc["fdd_rule_count"] == 92
    assert doc["analytics_count"] == 22
    assert doc["missing_fdd_rules"] == []
    assert doc["missing_analytics"] == []


def test_check_script_check_mode():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_sql_only_consumer.py"), "--check", "--inventory"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
