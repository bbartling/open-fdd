"""tests/parity/bench.py: size parsing, the scaling estimate and the summary table (no engine run)."""
import importlib.util
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("bench", HERE / "bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_sizes_are_parsed_and_sorted_by_volume():
    assert bench.parse_sizes("16x7, 4x7,4x7,2x30") == [(4, 7), (2, 30), (16, 7)]
    for bad in ("", "4", "4x", "0x7", "ax7"):
        with pytest.raises(ValueError):
            bench.parse_sizes(bad)


def test_scaling_is_the_log_ratio():
    assert bench.scaling(10.0, 20.0, 100, 200) == 1.0
    assert bench.scaling(10.0, 40.0, 100, 200) == 2.0
    assert bench.scaling(0.0, 40.0, 100, 200) is None
    assert bench.scaling(10.0, 40.0, 200, 200) is None


def _report():
    def eng(r1, r2, errors=None):
        return {"load_ms": 1.0, "rule_ms": {"A": r1, "B": r2}, "rows": {"A": 1, "B": 1}, "errors": errors or {}}
    return {
        "generated": "t", "machine": "m", "profile": "basic", "seed": 0, "repeat": 1, "engines": ["duckdb-py"],
        "sizes": [
            {"label": "1x1", "history_rows": 100, "engines": {"duckdb-py": eng(1.0, 10.0)}},
            {"label": "4x1", "history_rows": 400, "engines": {"duckdb-py": eng(16.0, 20.0, {"duckdb-py B": "boom"})}},
        ],
    }


def test_regression_warns_on_slower_time_and_worse_scaling():
    base = _report()
    cur = _report()
    cur["sizes"][0]["engines"]["duckdb-py"]["rule_ms"]["A"] = 1.0
    cur["sizes"][1]["engines"]["duckdb-py"]["rule_ms"]["A"] = 40.0
    cur["rules"] = bench.summarize(cur)
    warns = bench.regression_warnings(base, cur, time_ratio=1.5, scaling_delta=0.1)
    kinds = {w["kind"] for w in warns}
    assert "scaling" in kinds
    cur["sizes"][1]["engines"]["duckdb-py"]["rule_ms"]["B"] = 30.0
    warns = bench.regression_warnings(base, cur, time_ratio=1.15, scaling_delta=10.0)
    time_b = [w for w in warns if w["kind"] == "time" and w["rule"] == "B"]
    assert time_b and time_b[0]["size"] == "4x1"


def test_summary_orders_by_largest_time_and_flags_superlinear_rules():
    rep = _report()
    rows = bench.summarize(rep)
    assert [r["rule"] for r in rows] == ["B", "A"]
    a = next(r for r in rows if r["rule"] == "A")
    assert a["scaling"] == 2.0 and a["share_pct"] == round(100 * 16 / 36, 1)
    b = next(r for r in rows if r["rule"] == "B")
    assert b["error"] == "boom"
    md = bench.markdown(rep, rows, top=5)
    assert "Scaling above 1.5: A." in md and "- B: boom" in md
