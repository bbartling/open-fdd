"""Wheel-shipped sql/fdd defaults are readable from the installed package layout."""
from __future__ import annotations

import importlib.resources

from open_fdd.parity.packaged_sql_data import load_json


def test_runtime_defaults_load_from_package_data():
    data = load_json("runtime_defaults.json")
    assert "MAX_GAP_HOURS" in data
    # Installed wheel must ship the file, not only the repo checkout path.
    root = importlib.resources.files("open_fdd") / "data" / "runtime_defaults.json"
    assert root.is_file()
