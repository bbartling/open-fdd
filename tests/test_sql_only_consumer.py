"""SQL-only consumer CI (#2119): bundle + wheel inventory without RDF."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.architecture.sql_only_consumer import (
    evaluate_sql_only_consumer,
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


@pytest.mark.timeout(600)
def test_sql_only_consumer_full_inventory():
    report = evaluate_sql_only_consumer()
    inv = report.inventory_dict()
    assert inv["missing_fdd_rules"] == []
    assert inv["missing_analytics"] == []
    assert inv["fdd_rule_count"] == 92
    assert inv["analytics_count"] == 22
    assert report.ok, report.problems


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