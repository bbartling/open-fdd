"""Engine-neutral integration contract: generic reference bundle bind → scratch → run."""
from __future__ import annotations

import json

import pytest

from open_fdd.integration.reference import BUNDLE_DIR, bind_layer, golden_rules, load_reference_dataset, manifest
from open_fdd.parity import Policy, compare, generate, reference

pytest.importorskip("pandas")


def test_reference_bundle_matches_generator():
    m = manifest()
    ds = load_reference_dataset()
    expect = generate(m["seed"], m["equips"], m["days"], m["profile"])
    assert ds.content_hash() == expect.content_hash() == m["content_hash"]


def test_bind_layer_covers_non_null_history_cells():
    ds = load_reference_dataset()
    points, samples = bind_layer()
    keys = {(p["site_id"], p["point_key"]) for p in points}
    for site_id, point_key, _ts, _v in samples:
        assert (site_id, point_key) in keys
    assert len(points) > 0 and len(samples) > 0
    # Every bound point belongs to the generic reference site.
    assert {p["site_id"] for p in points} == {manifest()["site_id"]}
    assert any(p.get("binding_scope") == "weather" for p in points)
    wx_keys = {p["point_key"] for p in points if p.get("equipment_id") == manifest().get("weather_equipment_id", "site-weather")}
    assert "site-weather/weather_service_air_temperature" in wx_keys
    # Round trip through the export script (equipment history + site weather bind).
    import importlib.util

    export_path = __import__("pathlib").Path(__file__).resolve().parents[1] / "scripts/nf/export_integration_reference.py"
    spec = importlib.util.spec_from_file_location("export_ir", export_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    files = mod.build_bundle()
    exp_points = files["points.json"]["points"]
    exp_samples = []
    for point_key, block in files["samples.json"]["series"].items():
        for ts_ms, value in zip(block["ts_ms"], block["value"]):
            exp_samples.append((block["site_id"], point_key, ts_ms, value))
    assert json.dumps(points, sort_keys=True) == json.dumps(exp_points, sort_keys=True)
    assert samples == sorted(exp_samples, key=lambda r: (r[1], r[2]))


def test_golden_matches_pandas_reference():
    ds = load_reference_dataset()
    rule_ids = manifest()["golden_rules"]
    ref = reference(ds, rule_ids)
    shipped = golden_rules()
    assert set(shipped) == set(rule_ids)
    for rid in rule_ids:
        assert shipped[rid] == ref[rid]


def test_reference_bundle_duckdb_py_matches_golden():
    from open_fdd.parity import run_adapter
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    ds = load_reference_dataset()
    rule_ids = manifest()["golden_rules"]
    ref = golden_rules()
    rows = run_adapter(DuckDBAdapter(), ds, rule_ids)
    verdict = compare(rows, ref, Policy.default(stress=False, require_all_twins=False))
    assert verdict.ok, verdict.summary()


def test_reference_bundle_datafusion_matches_golden():
    pytest.importorskip("datafusion")
    from open_fdd.parity import run_adapter
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    ds = load_reference_dataset()
    rule_ids = manifest()["golden_rules"]
    ref = golden_rules()
    rows = run_adapter(DataFusionAdapter(), ds, rule_ids)
    verdict = compare(rows, ref, Policy.default(stress=False, require_all_twins=False))
    assert verdict.ok, verdict.summary()


def test_bundle_files_present():
    for name in ("manifest.json", "canonical.json", "points.json", "samples.json", "golden.json", "hashes.json"):
        assert (BUNDLE_DIR / name).is_file()
