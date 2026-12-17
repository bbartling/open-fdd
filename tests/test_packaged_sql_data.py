"""Wheel-shipped sql/fdd defaults are readable from the installed package layout."""
from __future__ import annotations

import importlib.resources

from open_fdd.parity.metric_ids import METRIC_RULE_IDS
from open_fdd.parity.metric_twins import reference_metric_rule
from open_fdd.parity.packaged_sql_data import load_json


def test_runtime_defaults_load_from_package_data():
    data = load_json("runtime_defaults.json")
    assert "MAX_GAP_HOURS" in data
    # Installed wheel must ship the file, not only the repo checkout path.
    root = importlib.resources.files("open_fdd") / "data" / "runtime_defaults.json"
    assert root.is_file()


def test_reference_metric_rule_importable_with_packaged_data():
    assert callable(reference_metric_rule)
    assert METRIC_RULE_IDS
    assert load_json("sensor_sweep_limits.json")["defaults"]
