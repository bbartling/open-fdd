"""Production DataFusion benchmark harness (#1835)."""
from __future__ import annotations

import pytest

from open_fdd.runtime.datafusion.benchmark import run_benchmark


def test_benchmark_w1_smoke():
    pytest.importorskip("datafusion")
    pytest.importorskip("duckdb")
    rep = run_benchmark(["W1"], engines=("datafusion", "duckdb-py"), seed=0)
    assert rep["reports"][0]["workload"] == "W1"
    for eng in rep["reports"][0]["engines"]:
        assert eng["error_count"] == 0, eng
        assert eng["rules_ms"] > 0
