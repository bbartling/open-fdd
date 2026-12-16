"""Exists-decorrelation pack rules execute on DataFusion via the parity adapter (slice B, #1835)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("datafusion")
pytest.importorskip("pyarrow")

from open_fdd.parity.datafusion_adapter import DataFusionAdapter
from open_fdd.parity.datafusion_sql import EXISTS_DECORRELATION_RULE_IDS
from open_fdd.parity.dataset import Dataset, generate

ROOT = Path(__file__).resolve().parents[2]
PACK_PG_PATH = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"


@pytest.fixture
def empty_dataset() -> Dataset:
    ds = generate(0, 1, 1, "basic")
    ds.history.clear()
    ds.weather.clear()
    ds.utility_interval.clear()
    ds.utility_monthly.clear()
    ds.sweep_series.clear()
    return ds


def test_exists_decorrelation_rules_execute_on_empty_schema(empty_dataset: Dataset) -> None:
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
    adapter = DataFusionAdapter(pack_path=PACK_PG_PATH)
    adapter.load(empty_dataset)
    try:
        out = adapter.run(EXISTS_DECORRELATION_RULE_IDS)
        assert adapter.stats.get("errors") == {}, adapter.stats.get("errors")
        for rid in EXISTS_DECORRELATION_RULE_IDS:
            assert rid in out
            assert isinstance(out[rid], list)
            assert rid in pack["rules"]
    finally:
        adapter.close()
