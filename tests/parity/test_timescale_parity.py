"""The pandas == SQL verdict on a real TimescaleDB, from raw samples to stored results, and the pinned baseline.

The database tests need a disposable TimescaleDB (PGURL + OPENFDD_TS_TEST_DISPOSABLE=1). CI's TimescaleDB job sets both and
fails when a test is skipped.
"""
import json

import pytest

from adapters import DuckDBAdapter, TimescaleAdapter, native_scale, timescale_configured
from open_fdd.parity import Policy, compare, expected_identities_from_dataset, from_imperial, generate, reference, to_imperial
from stress import BASELINE, engines_disagree

_BASE = json.loads(BASELINE.read_text(encoding="utf-8"))["datasets"]
PINNED = next(d for d in _BASE if (d["equips"], d["days"]) == (4, 3))   # the fast size; CI's stress run pins 8 x 7


@pytest.fixture(scope="module")
def ds():
    return generate(PINNED["seed"], PINNED["equips"], PINNED["days"], PINNED["profile"])


def _duckdb(ds):
    adapter = DuckDBAdapter()
    adapter.load(ds)
    try:
        return adapter.run()
    finally:
        adapter.close()


def _pinned_verdict(ds, rows):
    verdict = compare(rows, reference(ds), Policy.default(PINNED["profile"], stress=True),
                      expected_identities=expected_identities_from_dataset(ds))
    assert {k: verdict.to_dict()[k] for k in PINNED["verdict"]} == PINNED["verdict"], (verdict.summary(), verdict.unexpected_rules)


def test_baseline_file_is_the_documented_verdict():
    assert [d["verdict"] for d in _BASE] == [{"compared": 92, "matched": 92, "known_divergent": 0, "unexpected": 0}] * 2


def test_core_rows_describe_the_dataset(ds):
    points, samples = ds.to_core_rows()
    keys = {p["point_key"] for p in points}
    assert len(keys) == len(points), "point_key is unique within the site"
    assert {p["site_id"] for p in points} == {"parity"}
    assert {s[1] for s in samples} == keys, "every point has samples and every sample a point"
    series = [p for p in points if p.get("series")]
    assert {p["point_key"] for p in series} == {s["series_id"] for s in ds.series if s["equipment_id"] in {p["equipment_id"] for p in points}}
    assert all(p["kind"] in ("numeric", "bool", "text") for p in points)
    by_key = {}
    for _site, key, ts, value in samples:
        by_key.setdefault(key, {})[ts] = value
    for row in ds.history[:50]:
        for column in ("discharge_air_temperature", "outdoor_air_intake_temperature", "supply_fan_operating_status"):
            v = row.get(column)
            assert (by_key.get(f"{row['equipment_id']}/{column}", {}).get(row["ts"])) == v


def test_imperial_round_trip_is_exact_with_the_nf_ingest_constants(ds):
    back = from_imperial(to_imperial(ds))
    for a, b in zip(ds.history, back.history):
        for k, v in a.items():
            w = b[k]
            if isinstance(v, float):
                assert abs(v - w) <= 1e-9 + 1e-9 * abs(v), (k, v, w)
            else:
                assert v == w


def test_stored_scale_and_offset_turn_native_samples_into_the_si_dataset(ds):
    si = {(key, ts): value for _site, key, ts, value in ds.to_core_rows()[1]}
    points, samples = to_imperial(ds).to_core_rows()
    scales = {p["point_key"]: native_scale(p["unit"]) for p in points}
    assert {scale for scale in scales.values()} > {(1.0, 0.0)}, "the dataset has points that need converting"
    for _site, key, ts, value in samples:
        scale, offset = scales[key]
        assert value * scale + offset == pytest.approx(si[key, ts], rel=1e-9, abs=1e-9), key


@pytest.mark.skipif(not timescale_configured(), reason="PGURL + OPENFDD_TS_TEST_DISPOSABLE=1 (a disposable TimescaleDB) required")
@pytest.mark.parametrize("ingest", ["si", "native"])
def test_timescale_through_the_core_tables_reproduces_the_verdict(ds, ingest):
    adapter = TimescaleAdapter(ingest=ingest)
    adapter.load(ds)
    rows = adapter.run()
    raw = adapter.raw
    assert raw["errors"] == {}
    assert raw["history_mismatches"] == [], "history == SI dataset cell for cell (1e-9 relative)"
    assert raw["stored"]["rows"] == raw["stored"]["first_write"] == raw["stored"]["second_write"] > 0, "a re-run adds no rows"
    assert set(raw["statuses"]) == {"PASS", "FAULT", "INCONCLUSIVE", "METRIC"}, "the second write replaced every wrong status"
    assert raw["index_plan"] and all("Index" in scan for scan in raw["index_plan"]), raw["index_plan"]
    # an imperial round trip moves a value by ~1e-15, which can flip a sample sitting exactly on a threshold (#1758):
    # judge native ingest on the values the store returned
    seen = ds if ingest == "si" else adapter.loaded_dataset(ds)
    assert engines_disagree({"duckdb": _duckdb(seen), "timescale": rows}, "timescale", ref_engine="duckdb") == []
    _pinned_verdict(seen, rows)


@pytest.mark.skipif(not timescale_configured(), reason="PGURL + OPENFDD_TS_TEST_DISPOSABLE=1 (a disposable TimescaleDB) required")
@pytest.mark.parametrize("profile", ["edge", "inject"])
def test_native_units_with_duplicates_gaps_and_planted_faults(profile):
    """Imperial samples and weather on the hard datasets: the stored SI values give TimescaleDB and DuckDB the same rows."""
    dataset = generate(0, 4, 3, profile)
    adapter = TimescaleAdapter(ingest="native")
    adapter.load(dataset)
    rows = adapter.run()
    assert adapter.raw["errors"] == {}
    assert adapter.raw["history_mismatches"] == []
    assert engines_disagree({"duckdb": _duckdb(adapter.loaded_dataset(dataset)), "timescale": rows}, "timescale", ref_engine="duckdb") == []
