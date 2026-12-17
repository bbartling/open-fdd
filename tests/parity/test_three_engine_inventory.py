"""Three-engine parity inventory pins and execution smoke (#1835 slice D)."""
from __future__ import annotations

import pytest

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

from open_fdd.parity.three_engine_coverage import (  # noqa: E402
    ANALYTICS_QUERY_COUNT,
    FAULT_RULE_COUNT,
    analytics_query_names,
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

    ds = generate(0, 1, 1, "basic")
    ds.history.clear()
    ds.weather.clear()
    ds.utility_interval.clear()
    ds.utility_monthly.clear()
    ds.sweep_series.clear()
    ad = DataFusionAdapter(pack_path=ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json")
    ad.load(ds)
    try:
        ad.run()
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]


@pytest.mark.skip(reason="#1835 slice D: analytics_leg has no datafusion engine yet")
def test_datafusion_analytics_all_22_match():
    pytest.importorskip("datafusion")
    from open_fdd.parity import analytics_leg as al
    from open_fdd.parity import generate

    rep = al.run_analytics(generate(0, 2, 1, "basic"), ["duckdb", "datafusion"])
    bad = {n: q for n, q in rep["queries"].items() if q.get("verdict") != "match"}
    assert not bad, al.summary(rep)
