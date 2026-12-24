"""Production DataFusion runtime (#1835)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_runtime_prove_empty_schema():
    pytest.importorskip("datafusion")
    from open_fdd.runtime.datafusion import DataFusionFddRuntime

    rt = DataFusionFddRuntime(pack_path=ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json")
    try:
        failed = rt.prove_pack_executes()
    finally:
        rt.close()
    assert failed == [], failed


def test_pilot_rules_match_pandas_on_basic():
    pytest.importorskip("datafusion")
    from open_fdd.parity import Policy, compare, generate, reference
    from open_fdd.runtime.datafusion import PILOT_RULE_IDS, DataFusionFddRuntime

    ds = generate(0, 2, 3, "basic")
    rt = DataFusionFddRuntime(pack_path=ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json")
    try:
        rt.load_dataset(ds)
        rows = rt.run_fdd(PILOT_RULE_IDS)
    finally:
        rt.close()
    assert not rt.stats.get("errors"), rt.stats.get("errors")
    ref = reference(ds, PILOT_RULE_IDS)
    verdict = compare({rid: rows[rid] for rid in PILOT_RULE_IDS}, ref, Policy.default("basic"))
    assert verdict.unexpected_rules == [], verdict.summary()


def test_parquet_round_trip_matches_dataset_adapter():
    pytest.importorskip("datafusion")
    import tempfile

    from open_fdd.parity import generate
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter
    from open_fdd.runtime.datafusion import DataFusionFddRuntime

    pack = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"
    ds = generate(0, 2, 1, "basic")
    import pyarrow as pa
    import pyarrow.parquet as pq

    from open_fdd.parity.datafusion_adapter import DataFusionAdapter, _rows_to_batch
    from open_fdd.parity.duckdb_adapter import _table_columns
    from open_fdd.parity.zone_fraction import apply_zone_satisfied_fraction_to_history

    pack_obj = json.loads(pack.read_text(encoding="utf-8"))
    cols = _table_columns(pack_obj, ds)
    history = apply_zone_satisfied_fraction_to_history(ds.history)
    with tempfile.TemporaryDirectory() as tmp:
        paths = {}
        for table in ("history", "weather"):
            spec = cols[table]
            rows = history if table == "history" else ds.weather
            batch = _rows_to_batch(spec, rows)
            path = Path(tmp) / f"{table}.parquet"
            pq.write_table(pa.Table.from_batches([batch]), path)
            paths[table] = path
        ad = DataFusionAdapter(pack_path=pack)
        ad.load(ds)
        try:
            ad_out = ad.run(["FC1"])
        finally:
            ad.close()
        rt = DataFusionFddRuntime(pack_path=pack)
        try:
            rt.load_parquet_tables(paths)
            rt_out = rt.run_fdd(["FC1"])
        finally:
            rt.close()
    sort_key = lambda r: r.get("equipment_id")
    assert sorted(ad_out["FC1"], key=sort_key) == sorted(rt_out["FC1"], key=sort_key)


def test_cli_run_compares_exactly_the_rules_it_ran(capsys):
    """The strict comparator rejects missing rules, so the oracle must cover the same set (was: always all 92)."""
    from open_fdd.runtime.datafusion.cli import main

    assert main(["run", "--size", "2x1@edge", "--rules", "FC1,SV-RANGE", "--compare-pandas"]) == 0
    assert "compared=2 matched=2" in capsys.readouterr().out
    assert main(["run", "--size", "2x1@basic", "--compare-pandas"]) == 0
    assert "compared=92 matched=92" in capsys.readouterr().out
