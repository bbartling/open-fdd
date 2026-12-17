"""Three-engine parity inventory pins and execution smoke (#1835 slice D)."""
from __future__ import annotations

import pytest

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

from open_fdd.parity.three_engine_coverage import (  # noqa: E402
    ANALYTICS_QUERY_COUNT,
    FAULT_RULE_COUNT,
    analytics_query_names,
    coverage_from_inventory,
    fault_rule_ids,
)


def test_fault_rule_inventory_is_92():
    assert len(fault_rule_ids()) == FAULT_RULE_COUNT == 92


def test_analytics_inventory_is_22():
    assert len(analytics_query_names()) == ANALYTICS_QUERY_COUNT == 22


def test_datafusion_executes_all_rules_on_empty_schema():
    pytest.importorskip("datafusion")
    from open_fdd.parity import generate
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    expected = set(fault_rule_ids())
    ds = generate(0, 1, 1, "basic")
    ds.history.clear()
    ds.weather.clear()
    ds.utility_interval.clear()
    ds.utility_monthly.clear()
    ds.sweep_series.clear()
    ad = DataFusionAdapter(pack_path=ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json")
    ad.load(ds)
    try:
        out = ad.run()
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    assert set(out) == expected, f"missing rules: {expected - set(out)} extra: {set(out) - expected}"


def test_datafusion_analytics_all_22_match():
    pytest.importorskip("datafusion")
    from open_fdd.parity import analytics_leg as al
    from open_fdd.parity import generate

    names = set(analytics_query_names())
    engines = ["duckdb", "datafusion"]
    rep = al.run_analytics(generate(0, 2, 1, "basic"), engines)
    assert rep["engines"] == engines
    assert set(rep["queries"]) == names
    bad = {}
    for n in names:
        q = rep["queries"][n]
        assert set(q["engines"]) == set(engines), (n, q.get("engines"))
        for eng in engines:
            v = q["engines"][eng].get("verdict")
            if v != "match":
                bad.setdefault(n, {})[eng] = q["engines"][eng]
    assert not bad, al.summary(rep)


def test_datafusion_analytics_edge_profile_matches():
    pytest.importorskip("datafusion")
    from open_fdd.parity import analytics_leg as al
    from open_fdd.parity import generate

    rep = al.run_analytics(generate(0, 2, 1, "edge"), ["duckdb", "datafusion"])
    assert rep["ok"], al.summary(rep)


def test_coverage_counts_helpers():
    c = coverage_from_inventory(
        rules_executed=92,
        rules_parity_compared=92,
        analytics_executed=22,
        analytics_parity=22,
    )
    assert c.rules_executed == 92 and c.rules_parity == 92 and c.analytics_parity == 22
    assert "executed 92/92" in c.rules_line()
    assert "22/22" in c.analytics_line()
