"""The analytics stress leg (#1957): the coverage guard and a 2x1 smoke on DuckDB.

The full leg runs in the nightly ``parity-stress.yml`` (``stress.py --analytics`` at 4x3 and 8x7); this is the PR-time check
that it still runs, that every ``sql/analytics/*.sql`` is in it (or listed with a reason), and that the comparison catches a
difference.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from open_fdd.parity import analytics_leg as al  # noqa: E402


def test_every_analytics_query_is_in_the_leg_or_listed_with_a_reason():
    assert al.coverage_problems() == []
    assert len(al.analytics_queries()) == 22                        # a new query is a deliberate edit here and in CASES


def test_every_case_has_both_sides_and_a_key():
    for name, cs in al.CASES.items():
        assert cs.ref is not None and cs.key, name


def test_compare_catches_a_difference_and_honours_the_tolerance():
    a = pd.DataFrame({"k": [1, 2], "v": [1.0, 2.0]})
    assert al.compare_frames(a, a.assign(v=[1.0, 2.0 + 5e-10]), ["k"], None, al.TOL_ABS) == []
    assert al.compare_frames(a, a.assign(v=[1.0, 2.0 + 1e-6]), ["k"], None, al.TOL_ABS)
    assert al.compare_frames(a, a.iloc[:1], ["k"], None, al.TOL_ABS)                   # a missing row
    assert al.compare_frames(a, a.assign(v=[1.0, None]), ["k"], None, al.TOL_ABS)      # NULL vs value
    assert al.compare_frames(a.iloc[:0], a.iloc[:0], ["k"], None, al.TOL_ABS) == []


def test_smoke_all_queries_match_on_duckdb_2x1():
    pytest.importorskip("duckdb")
    from open_fdd.parity import generate

    rep = al.run_analytics(generate(0, 2, 1, "basic"), ["duckdb"])
    bad = {n: q for n, q in rep["queries"].items() if q["verdict"] != "match"}
    assert not bad, al.summary(rep)
    assert rep["counts"]["match"] == len(al.CASES)


def test_smoke_all_queries_match_on_datafusion_2x1():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate

    rep = al.run_analytics(generate(0, 2, 1, "basic"), ["datafusion"])
    bad = {n: q for n, q in rep["queries"].items() if q["verdict"] != "match"}
    assert not bad, al.summary(rep)
    assert rep["counts"]["match"] == len(al.CASES)


def test_smoke_all_queries_match_on_duckdb_2x3_edge():
    """Edge stamps can repeat (dupes, jitter); analytics ingest must match pandas_ref sorted equip frames."""
    pytest.importorskip("duckdb")
    from open_fdd.parity import generate

    rep = al.run_analytics(generate(0, 2, 3, "edge"), ["duckdb"])
    bad = {n: q for n, q in rep["queries"].items() if q["verdict"] != "match"}
    assert not bad, al.summary(rep)
    assert rep["counts"]["match"] == len(al.CASES)
