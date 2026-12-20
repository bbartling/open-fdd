"""stress.py must not drop DataFusion from the analytics leg (#1835 Codex review)."""
from __future__ import annotations

from open_fdd.parity.analytics_leg import analytics_engines_from_stress_cli


def test_stress_cli_includes_datafusion_in_analytics():
    assert analytics_engines_from_stress_cli(["duckdb-py", "datafusion"]) == ["duckdb", "datafusion"]


def test_stress_cli_datafusion_only():
    assert analytics_engines_from_stress_cli(["datafusion"]) == ["datafusion"]


def test_stress_cli_rejects_empty_analytics_set():
    assert analytics_engines_from_stress_cli(["timescale", "postgres"]) == ["postgres"]
