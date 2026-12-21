"""Architecture scorecard and database complexity budget (#2118 / #2119)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.architecture.gate0_adapter import persistent_ddl_snapshot
from open_fdd.architecture.independent_consumer import run_three_path_fc1_demo
from open_fdd.architecture.scorecard import evaluate_scorecard, load_manifest

ROOT = Path(__file__).resolve().parents[1]


def _check_module():
    path = ROOT / "scripts/check_architecture_scorecard.py"
    spec = importlib.util.spec_from_file_location("check_architecture_scorecard", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_scorecard_manifest_loads():
    m = load_manifest()
    assert m["manifest_version"] == "1.0.0"
    assert m["budgets"]["full_reference_permanent_tables_max"] == 10
    assert len(m["reference_core_tables"]) == 4
    assert len(m["rdf_projection_tables"]) == 5


def test_evaluate_scorecard_passes_on_release_branch():
    report = evaluate_scorecard()
    assert report.ok, report.summary()


def test_check_script_inventory_exit_zero():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_architecture_scorecard.py"), "--inventory"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["ok"] is True
    assert doc["inventory"]["combined_permanent_count"] <= 10


def test_check_script_check_mode():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_architecture_scorecard.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_rdf_projection_wheel_mirror_matches_source():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/nf/build_rdf_projection_schema.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_adding_shacl_shape_zero_persistent_ddl_change(tmp_path):
    pytest.importorskip("shifty")
    duckdb = pytest.importorskip("duckdb")
    from open_fdd.architecture.gate0_adapter import (
        add_shape_to_shapes_file,
        apply_persistent_ddl,
        count_persistent_tables,
        model_hash,
        refresh_shifty_db,
        upsert_gate0_from_shifty,
    )
    from open_fdd.binding.model import load_catalog
    from open_fdd.ontology_audit import shape_maps as sm
    import sqlite3

    before_files = persistent_ddl_snapshot()
    model_path, shapes_path = sm.spike_data_paths()
    fragment = (ROOT / "tests/fixtures/gate0_extra_shape_fragment.ttl").read_text(encoding="utf-8")
    edited_shapes = tmp_path / "shapes-extra.ttl"
    edited_shapes.write_text(add_shape_to_shapes_file(shapes_path, fragment), encoding="utf-8")
    shy_db = refresh_shifty_db(model_path, edited_shapes, tmp_path / "shy.sqlite")
    after_files = persistent_ddl_snapshot()
    assert before_files == after_files

    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    shy_conn = sqlite3.connect(shy_db)
    con = duckdb.connect()
    try:
        apply_persistent_ddl(con)
        n_before = count_persistent_tables(con)
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=sm.RULE_SHAPE_TABLE["FC1"],
            rule_id="FC1",
            site_id="generic-site-1",
            required_roles=required,
            ts_map=sm.point_timeseries_map(model_path),
            model_path=model_path,
            shapes_path=edited_shapes,
            shape_local_name="Fc1Shape",
        )
        n_after = count_persistent_tables(con)
        assert n_before == n_after == before_files.projection_count
        assert model_hash(model_path, edited_shapes) != model_hash(model_path, shapes_path)
    finally:
        shy_conn.close()
        con.close()


def test_flagship_notebook_committed():
    pytest.importorskip("nbformat")
    from pathlib import Path

    import nbformat

    path = ROOT / "examples/notebooks/rdf_to_fault_detection.ipynb"
    assert path.is_file(), "run scripts/build_rdf_education_notebook.py --execute"
    nb = nbformat.read(path, as_version=4)
    code_cells = [c for c in nb.cells if c.cell_type == "code"]
    assert 8 <= len(nb.cells) <= 15
    assert all(c.get("outputs") for c in code_cells)
    assert any(
        o.get("data", {}).get("image/png")
        for c in code_cells
        for o in c.get("outputs", [])
    )
    md = "\n".join(c.source for c in nb.cells if c.cell_type == "markdown")
    assert "{{>" not in md and "issue #" not in md.lower()


def test_three_path_fc1_outputs_match(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    results = run_three_path_fc1_demo(tmp_path, fault=True)
    a = results["A"].fault_hours
    b = results["B"].fault_hours
    c = results["C"].fault_hours
    assert a is not None and a > 0
    assert b == pytest.approx(a, abs=0.05)
    assert c == pytest.approx(a, abs=0.05)
