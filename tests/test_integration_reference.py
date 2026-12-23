"""Engine-neutral integration contract: generic reference bundle bind → scratch → run."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from open_fdd.integration.reference import BUNDLE_DIR, bind_layer, golden_rules, load_reference_dataset, manifest
from open_fdd.parity import Policy, compare, expected_identities_from_dataset, generate, reference

pytest.importorskip("pandas")

ROOT = Path(__file__).resolve().parents[1]
_EXPORT = ROOT / "scripts/nf/export_integration_reference.py"


def _export_module():
    spec = importlib.util.spec_from_file_location("export_ir", _EXPORT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_shipped_bundle_bytes_match_hashes_json():
    mod = _export_module()
    committed = json.loads((BUNDLE_DIR / "hashes.json").read_bytes())["files"]
    for name in mod.PAYLOAD_FILES:
        digest = committed[name]
        on_disk = (BUNDLE_DIR / name).read_bytes()
        assert hashlib.sha256(on_disk).hexdigest() == digest
    stale = mod.verify_bundle_integrity(BUNDLE_DIR)
    assert stale == [], f"bundle integrity: {stale}"


def test_export_then_check_round_trip(tmp_path):
    mod = _export_module()
    out = tmp_path / "bundle"
    files = mod.build_bundle()
    mod.write_bundle(files, out)
    for name in mod.PAYLOAD_FILES:
        path = out / name
        assert path.read_bytes() == mod.serialize_payload(files[name])
    assert mod.verify_bundle_integrity(out) == []


def test_tampered_payload_fails_integrity(tmp_path):
    mod = _export_module()
    out = tmp_path / "bundle"
    mod.write_bundle(mod.build_bundle(), out)
    path = out / "manifest.json"
    path.write_bytes(path.read_bytes() + b" ")
    assert mod.verify_bundle_integrity(out) != []


def test_wheel_archives_match_hashes_json(tmp_path):
    mod = _export_module()
    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(wheel_dir)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    wheel = next(wheel_dir.glob("open_fdd-*.whl"))
    committed = json.loads((BUNDLE_DIR / "hashes.json").read_bytes())["files"]
    with zipfile.ZipFile(wheel) as zf:
        for name in mod.PAYLOAD_FILES:
            entry = f"open_fdd/data/integration_reference/{name}"
            assert entry in zf.namelist(), entry
            data = zf.read(entry)
            assert hashlib.sha256(data).hexdigest() == committed[name]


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
    mod = _export_module()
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
    verdict = compare(rows, ref, Policy.default(stress=False, require_all_twins=False),
                     expected_identities=expected_identities_from_dataset(ds))
    assert verdict.ok, verdict.summary()


def test_reference_bundle_datafusion_matches_golden():
    pytest.importorskip("datafusion")
    from open_fdd.parity import run_adapter
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    ds = load_reference_dataset()
    rule_ids = manifest()["golden_rules"]
    ref = golden_rules()
    rows = run_adapter(DataFusionAdapter(), ds, rule_ids)
    verdict = compare(rows, ref, Policy.default(stress=False, require_all_twins=False),
                     expected_identities=expected_identities_from_dataset(ds))
    assert verdict.ok, verdict.summary()


def test_bundle_files_present():
    for name in ("manifest.json", "canonical.json", "points.json", "samples.json", "golden.json", "hashes.json"):
        assert (BUNDLE_DIR / name).is_file()
