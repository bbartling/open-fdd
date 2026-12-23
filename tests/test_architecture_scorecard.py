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
    assert len(m["rdf_projection_tables"]) == 6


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
    assert "issue #" not in md.lower()
    assert "mode_stable" in md and "raw_fault" in md
    assert "{{>" not in md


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


def test_openfdd_roles_wheel_mirror_resolves_symlink():
    from open_fdd.architecture.ddl_inventory import mirror_file_bytes

    roles = ROOT / "roles/openfdd-roles.json"
    wheel = ROOT / "open_fdd/data/openfdd-roles.json"
    assert roles.is_file() and wheel.is_file()
    canonical = json.loads(mirror_file_bytes(roles).decode("utf-8"))
    packaged = json.loads(mirror_file_bytes(wheel, canonical_target=roles).decode("utf-8"))
    assert canonical == packaged


def test_projection_row_counts_and_two_subjects_same_role(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    import sqlite3

    from open_fdd.architecture.gate0_adapter import (
        apply_persistent_ddl,
        count_projection_objects,
        fc1_from_projection,
        upsert_gate0_from_shifty,
    )
    from open_fdd.binding.model import load_catalog
    from open_fdd.ontology_audit import shape_maps as sm
    from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL
    from open_fdd.rdf_bindings.subject import derive_subject_id

    duckdb = __import__("duckdb")
    model_path, shapes_path = sm.spike_data_paths()
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    site_id = "generic-site-1"
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    shy_path = sm.refresh_result_database(model_path, shapes_path, tmp_path / "shy.sqlite")
    shy_conn = sqlite3.connect(shy_path)
    con = duckdb.connect()
    try:
        apply_persistent_ddl(con)
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=sm.RULE_SHAPE_TABLE["FC1"],
            rule_id="FC1",
            site_id=site_id,
            required_roles=required,
            ts_map=sm.point_timeseries_map(model_path),
            model_path=model_path,
            shapes_path=shapes_path,
            shape_local_name="Fc1Shape",
        )
        counts = count_projection_objects(con)
        assert counts["fdd.rdf_point_bindings"] >= len(required)
        assert counts["fdd.binding_subject_map"] >= 1
        subj_a = derive_subject_id(site_id, "ts-dup-a")
        subj_b = derive_subject_id(site_id, "ts-dup-b")
        role = "discharge_air_static_pressure"
        for sid, ext in ((subj_a, "ts-dup-a"), (subj_b, "ts-dup-b")):
            con.execute(
                """
                INSERT INTO fdd.rdf_point_bindings
                  (site_id, equipment_uri, computation_id, role, subject_id, is_required,
                   point_uri, external_ref_id, binding_scope, target_si_unit, si_scale, si_offset,
                   value_count, unit_evidence_valid)
                VALUES (?, ?, 'SV-RANGE', ?, ?, TRUE, ?, ?, 'own', 'PA', 1.0, 0.0, 1, TRUE)
                """,
                [site_id, full_iri, role, sid, f"urn:pt:{ext}", ext],
            )
        twin_rows = con.execute(
            """
            SELECT subject_id FROM fdd.rdf_point_bindings
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'SV-RANGE' AND role = ?
            """,
            [site_id, full_iri, role],
        ).fetchall()
        subjects = {r[0] for r in twin_rows}
        assert EQUIPMENT_SUBJECT_SENTINEL not in subjects
        assert len(subjects) == 2

        series = sm.spike_fc1_point_series(fault=True)
        ok = fc1_from_projection(
            con,
            site_id=site_id,
            equipment_uri=full_iri,
            computation_id="FC1",
            required_roles=required,
            series=series,
        )
        assert ok["assessment"] == "ASSESSED"
        con.execute(
            """
            DELETE FROM fdd.rdf_point_bindings
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1'
              AND role = 'discharge_air_static_pressure'
            """,
            [site_id, full_iri],
        )
        blocked = fc1_from_projection(
            con,
            site_id=site_id,
            equipment_uri=full_iri,
            computation_id="FC1",
            required_roles=required,
            series=series,
        )
        assert blocked["assessment"] == "NOT_ASSESSED"
        assert blocked["fault_hours"] is None
    finally:
        shy_conn.close()
        con.close()


def test_binding_rows_replaced_on_role_resync(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    import sqlite3

    from open_fdd.architecture.gate0_adapter import apply_persistent_ddl, upsert_gate0_from_shifty
    from open_fdd.binding.model import load_catalog
    from open_fdd.ontology_audit import shape_maps as sm
    from open_fdd.rdf_bindings.constants import EQUIPMENT_SUBJECT_SENTINEL

    duckdb = __import__("duckdb")
    model_path, shapes_path = sm.spike_data_paths()
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    site_id = "generic-site-1"
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    shy_path = sm.refresh_result_database(model_path, shapes_path, tmp_path / "shy.sqlite")
    con = duckdb.connect()
    shy_conn = sqlite3.connect(shy_path)
    try:
        apply_persistent_ddl(con)
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=sm.RULE_SHAPE_TABLE["FC1"],
            rule_id="FC1",
            site_id=site_id,
            required_roles=required,
            ts_map=sm.point_timeseries_map(model_path),
            model_path=model_path,
            shapes_path=shapes_path,
            shape_local_name="Fc1Shape",
        )
        role = "discharge_air_static_pressure"
        con.execute(
            """
            DELETE FROM fdd.rdf_point_bindings
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1' AND role = ?
            """,
            [site_id, full_iri, role],
        )
        con.execute(
            """
            INSERT INTO fdd.rdf_point_bindings
              (site_id, equipment_uri, computation_id, role, subject_id, is_required,
               point_uri, external_ref_id, binding_scope, target_si_unit, si_scale, si_offset,
               value_count, unit_evidence_valid)
            VALUES (?, ?, 'FC1', ?, ?, TRUE, NULL, NULL, 'own', 'PA', 1.0, 0.0, 0, FALSE)
            """,
            [site_id, full_iri, role, EQUIPMENT_SUBJECT_SENTINEL],
        )
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=sm.RULE_SHAPE_TABLE["FC1"],
            rule_id="FC1",
            site_id=site_id,
            required_roles=required,
            ts_map=sm.point_timeseries_map(model_path),
            model_path=model_path,
            shapes_path=shapes_path,
            shape_local_name="Fc1Shape",
        )
        rows = con.execute(
            """
            SELECT subject_id, external_ref_id FROM fdd.rdf_point_bindings
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1' AND role = ?
            """,
            [site_id, full_iri, role],
        ).fetchall()
        assert len(rows) == 1
        assert rows[0][1] is not None
        assert rows[0][0] != EQUIPMENT_SUBJECT_SENTINEL
        valid = con.execute(
            """
            SELECT unit_evidence_valid FROM fdd.rdf_point_bindings
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1' AND role = ?
            """,
            [site_id, full_iri, role],
        ).fetchone()[0]
        assert valid is True
    finally:
        shy_conn.close()
        con.close()


def test_fc1_projection_rejects_untrusted_unit_evidence(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    import sqlite3

    from open_fdd.architecture.gate0_adapter import (
        apply_persistent_ddl,
        fc1_from_projection,
        upsert_gate0_from_shifty,
    )
    from open_fdd.binding.model import load_catalog
    from open_fdd.ontology_audit import shape_maps as sm

    duckdb = __import__("duckdb")
    model_path, shapes_path = sm.spike_data_paths()
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    site_id = "generic-site-1"
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    shy_path = sm.refresh_result_database(model_path, shapes_path, tmp_path / "shy.sqlite")
    con = duckdb.connect()
    shy_conn = sqlite3.connect(shy_path)
    try:
        apply_persistent_ddl(con)
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=sm.RULE_SHAPE_TABLE["FC1"],
            rule_id="FC1",
            site_id=site_id,
            required_roles=required,
            ts_map=sm.point_timeseries_map(model_path),
            model_path=model_path,
            shapes_path=shapes_path,
            shape_local_name="Fc1Shape",
        )
        series = sm.spike_fc1_point_series(fault=True)
        assert (
            fc1_from_projection(
                con,
                site_id=site_id,
                equipment_uri=full_iri,
                computation_id="FC1",
                required_roles=required,
                series=series,
            )["assessment"]
            == "ASSESSED"
        )
        con.execute(
            """
            UPDATE fdd.rdf_point_bindings
            SET unit_evidence_valid = FALSE
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1'
              AND role = 'discharge_air_static_pressure'
            """,
            [site_id, full_iri],
        )
        blocked = fc1_from_projection(
            con,
            site_id=site_id,
            equipment_uri=full_iri,
            computation_id="FC1",
            required_roles=required,
            series=series,
        )
        assert blocked["assessment"] == "NOT_ASSESSED"
        assert blocked["fault_hours"] is None
    finally:
        shy_conn.close()
        con.close()


def test_permanent_tables_in_sql_regression(tmp_path):
    from open_fdd.architecture.ddl_inventory import permanent_tables_in_sql

    sql = tmp_path / "sample.sql"
    sql.write_text(
        """
        -- CREATE TABLE ghost (id INT);
        CREATE TABLE temperature_history (v DOUBLE);
        CREATE TABLE "extra_table" (v DOUBLE);
        CREATE TABLE fdd.point (id INT);
        CREATE TABLE fdd . spaced (id INT);
        CREATE TABLE fdd."extra--table" (id INT);
        CREATE TABLE fdd.extra AS SELECT 1 AS value;
        CREATE TEMP TABLE scratch_only (id INT);
        CREATE TEMPORARY TABLE IF NOT EXISTS session_rows (id INT);
        """,
        encoding="utf-8",
    )
    names = permanent_tables_in_sql(sql)
    assert "temperature_history" in names
    assert "extra_table" in names
    assert "fdd.point" in names
    assert "fdd.spaced" in names
    assert "fdd.extra--table" in names
    assert "fdd.extra" in names
    assert "scratch_only" not in names
    assert "session_rows" not in names
    assert "ghost" not in names


def test_permanent_tables_ignores_create_table_inside_string_literal(tmp_path):
    from open_fdd.architecture.ddl_inventory import permanent_tables_in_sql

    sql = tmp_path / "literal.sql"
    sql.write_text(
        "SELECT '-- CREATE TABLE fdd.ghost (id INT);';\nCREATE TABLE fdd.real (id INT);\n",
        encoding="utf-8",
    )
    names = permanent_tables_in_sql(sql)
    assert "fdd.real" in names
    assert "fdd.ghost" not in names


def test_count_create_table_ignores_comments_in_rules(tmp_path):
    from open_fdd.architecture.ddl_inventory import count_create_table_in_tree

    rule = tmp_path / "fake_rule.sql"
    rule.write_text("-- Do not use CREATE TABLE here\nSELECT 1;\n", encoding="utf-8")
    assert count_create_table_in_tree(tmp_path, "*.sql") == []


def test_mirror_pointer_resolves_to_canonical(tmp_path, monkeypatch):
    from open_fdd.architecture import ddl_inventory as inv

    monkeypatch.setattr(inv, "ROOT", tmp_path)
    canonical = tmp_path / "roles" / "openfdd-roles.json"
    canonical.parent.mkdir(parents=True)
    canonical.write_text('{"ok": true}', encoding="utf-8")
    mirror = tmp_path / "open_fdd" / "data"
    mirror.mkdir(parents=True)
    wheel = mirror / "openfdd-roles.json"
    wheel.write_text("../../roles/openfdd-roles.json\n", encoding="utf-8")
    assert inv.mirror_file_bytes(wheel, canonical_target=canonical) == inv.lf(canonical.read_bytes())
    wheel.write_text("../../wrong/roles/openfdd-roles.json\n", encoding="utf-8")
    assert inv.mirror_file_bytes(wheel, canonical_target=canonical) == inv.lf(wheel.read_bytes())


def test_fc1_four_engine_parity_includes_datafusion(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    pytest.importorskip("datafusion")
    from open_fdd.architecture.independent_consumer import (
        assert_fc1_engine_parity,
        path_a_standalone_sql,
        path_b_pandas,
        path_c_rdf_shacl_shifty,
        path_d_datafusion,
    )
    from open_fdd.binding.turtle import read_turtle
    from open_fdd.ontology_audit import shape_maps as sm

    model_path, shapes_path = sm.spike_data_paths()
    model = read_turtle(model_path)
    cat = sm.catalog_rule_bindings(model, "FC1")
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    bindings = sm.binding_rows_from_map({full_iri: cat["ahu-fc1-full"]}, by_focus_iri=True)
    series = sm.spike_fc1_point_series(fault=True)
    sql_h = path_a_standalone_sql(series, bindings, equipment_id=full_iri).fault_hours
    py_h = path_b_pandas(series, bindings, equipment_id=full_iri).fault_hours
    rd_h = path_c_rdf_shacl_shifty(
        tmp_path / "shy.sqlite", model_path, shapes_path, series, equipment_id=full_iri
    ).fault_hours
    df_h = path_d_datafusion(series, bindings, equipment_id=full_iri).fault_hours
    assert_fc1_engine_parity(sql_h, py_h, rd_h, df_h)


@pytest.mark.parametrize(
    "sql_h,py_h,rd_h,df_h",
    [
        (float("nan"), 1.0, 1.0, 1.0),
        (1.0, float("nan"), 1.0, 1.0),
        (1.0, 1.0, float("nan"), 1.0),
        (1.0, 1.0, 1.0, float("nan")),
    ],
)
def test_assert_fc1_engine_parity_rejects_nan(sql_h, py_h, rd_h, df_h):
    from open_fdd.architecture.independent_consumer import assert_fc1_engine_parity

    with pytest.raises(AssertionError, match="finite"):
        assert_fc1_engine_parity(sql_h, py_h, rd_h, df_h)


def test_assert_fc1_engine_parity_rejects_finite_mismatch():
    from open_fdd.architecture.independent_consumer import assert_fc1_engine_parity

    with pytest.raises(AssertionError, match="DataFusion"):
        assert_fc1_engine_parity(1.9, 1.9, 1.9, 9.0)


def test_fc1_mode_delay_negative_control(tmp_path):
    pytest.importorskip("duckdb")
    pytest.importorskip("shifty")
    from open_fdd.architecture.independent_consumer import (
        fc1_mode_delay_negative_control,
        path_a_standalone_sql,
    )
    from open_fdd.binding.turtle import read_turtle
    from open_fdd.ontology_audit import shape_maps as sm

    model_path, shapes_path = sm.spike_data_paths()
    model = read_turtle(model_path)
    cat = sm.catalog_rule_bindings(model, "FC1")
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    bindings = sm.binding_rows_from_map({full_iri: cat["ahu-fc1-full"]}, by_focus_iri=True)
    series = sm.spike_fc1_point_series(fault=True)
    stable = path_a_standalone_sql(series, bindings, equipment_id=full_iri).fault_hours
    assert stable is not None and stable > 0
    fc1_mode_delay_negative_control(bindings, equipment_id=full_iri)


def test_fc1_displayed_snippet_respects_run_proof():
    pytest.importorskip("pandas")
    from open_fdd.architecture.education_fc1 import (
        evaluate_fc1_displayed_fault,
        fc1_notebook_require_run_proof,
        fc1_notebook_tuning_fractions,
    )
    from open_fdd.notebook.render import parameters

    tuning = {k: v["default"] for k, v in parameters("FC1").items()}
    err, fan_hi = fc1_notebook_tuning_fractions(tuning)
    require_run_proof = fc1_notebook_require_run_proof(tuning)

    def stable(_d):
        import pandas as pd

        return pd.Series(True, index=_d.index)

    on = _fc1_prepared_frame(100.0)
    off = on.copy()
    off["operating_status"] = 0.0
    assert evaluate_fc1_displayed_fault(
        on, err=err, fan_hi=fan_hi, mode_stable=stable, require_run_proof=require_run_proof
    ).iloc[0]
    assert not evaluate_fc1_displayed_fault(
        off, err=err, fan_hi=fan_hi, mode_stable=stable, require_run_proof=require_run_proof
    ).iloc[0]
    assert evaluate_fc1_displayed_fault(
        off, err=err, fan_hi=fan_hi, mode_stable=stable, require_run_proof=0.0
    ).iloc[0]


def _fc1_prepared_frame(speed_pct: float) -> "pd.DataFrame":
    import pandas as pd

    idx = pd.date_range("2024-06-03", periods=1, freq="5min", tz="UTC")
    return pd.DataFrame(
        [
            {
                "discharge_air_static_pressure": 80.0,
                "discharge_air_static_pressure_setpoint": 323.0,
                "supply_fan_speed_command": speed_pct,
                "supply_fan_operating_status": 1.0,
                "operating_status": 1.0,
            }
        ],
        index=idx,
    )


def test_fc1_displayed_pandas_snippet_executes_and_matches_canonical():
    pytest.importorskip("pandas")
    import pandas as pd
    from open_fdd.architecture.education_fc1 import (
        evaluate_fc1_displayed_fault,
        fc1_notebook_tuning_fractions,
        sql_fc1_fan_speed_satisfied,
    )
    from open_fdd.notebook.render import parameters

    tuning = {k: v["default"] for k, v in parameters("FC1").items()}
    err, fan_hi = fc1_notebook_tuning_fractions(tuning)
    assert fan_hi == pytest.approx(0.87, abs=0.01)

    def stable(_d: pd.DataFrame) -> pd.Series:
        return pd.Series(True, index=_d.index)

    def unstable(_d: pd.DataFrame) -> pd.Series:
        return pd.Series(False, index=_d.index)

    low = evaluate_fc1_displayed_fault(_fc1_prepared_frame(50.0), err=err, fan_hi=fan_hi, mode_stable=stable)
    assert not low.any()

    hi = evaluate_fc1_displayed_fault(_fc1_prepared_frame(87.0), err=err, fan_hi=fan_hi, mode_stable=stable)
    assert hi.all()

    blocked = evaluate_fc1_displayed_fault(_fc1_prepared_frame(100.0), err=err, fan_hi=fan_hi, mode_stable=unstable)
    assert not blocked.any()

    assert sql_fc1_fan_speed_satisfied(speed_percent=87.0, eps_vfd_percent=13.0)


def test_fc1_displayed_snippet_matches_sql_all_slider_and_speed_percents():
    pytest.importorskip("pandas")
    import pandas as pd
    pytest.importorskip("duckdb")
    from open_fdd.architecture.education_fc1 import (
        evaluate_fc1_displayed_fault,
        fc1_fan_hi_fraction,
        fc1_notebook_require_run_proof,
        fc1_notebook_tuning_fractions,
        fc1_pandas_params_from_catalog,
        fc1_sql_pack_fault_fires,
    )
    from open_fdd.notebook.render import parameters

    catalog = {k: v["default"] for k, v in parameters("FC1").items()}
    require_run_proof = fc1_notebook_require_run_proof(catalog)

    def stable(_d: pd.DataFrame) -> pd.Series:
        return pd.Series(True, index=_d.index)

    for eps_vfd_pct in range(51):
        tuning = {**catalog, "eps_vfd_spd": float(eps_vfd_pct)}
        err, fan_hi = fc1_notebook_tuning_fractions(tuning)
        assert fan_hi == fc1_fan_hi_fraction(tuning)
        assert fan_hi == (100.0 - eps_vfd_pct) / 100.0
        p = fc1_pandas_params_from_catalog(tuning)
        assert p["fan_hi"] == fan_hi
        threshold = 100 - eps_vfd_pct
        for neighbor in (threshold - 1, threshold, threshold + 1):
            if neighbor < 0 or neighbor > 100:
                continue
            shown = bool(
                evaluate_fc1_displayed_fault(
                    _fc1_prepared_frame(float(neighbor)),
                    err=err,
                    fan_hi=fan_hi,
                    mode_stable=stable,
                    require_run_proof=require_run_proof,
                ).iloc[0]
            )
            sql_gate = fc1_sql_pack_fault_fires(speed_percent=float(neighbor), tuning=tuning)
            assert shown == sql_gate

        for speed in range(101):
            shown = bool(
                evaluate_fc1_displayed_fault(
                    _fc1_prepared_frame(float(speed)),
                    err=err,
                    fan_hi=fan_hi,
                    mode_stable=stable,
                    require_run_proof=require_run_proof,
                ).iloc[0]
            )
            sql_gate = fc1_sql_pack_fault_fires(speed_percent=float(speed), tuning=tuning)
            assert shown == sql_gate


def test_fc1_eps_vfd_one_percent_boundary():
    pytest.importorskip("pandas")
    pytest.importorskip("duckdb")
    from open_fdd.architecture.education_fc1 import (
        evaluate_fc1_displayed_fault,
        fc1_notebook_require_run_proof,
        fc1_notebook_tuning_fractions,
        fc1_sql_pack_fault_fires,
    )

    tuning = {"eps_dsp": 29.8608, "eps_vfd_spd": 1.0, "confirm_min": 10.0}
    err, fan_hi = fc1_notebook_tuning_fractions(tuning)
    require_run_proof = fc1_notebook_require_run_proof(tuning)
    assert fan_hi == 0.99

    def stable(_d):
        import pandas as pd

        return pd.Series(True, index=_d.index)

    results = [
        bool(
            evaluate_fc1_displayed_fault(
                _fc1_prepared_frame(s),
                err=err,
                fan_hi=fan_hi,
                mode_stable=stable,
                require_run_proof=require_run_proof,
            ).iloc[0]
        )
        for s in (50.0, 87.0, 99.0)
    ]
    sql_results = [fc1_sql_pack_fault_fires(speed_percent=s, tuning=tuning) for s in (50.0, 87.0, 99.0)]
    assert results == sql_results == [False, False, True]


def test_fc1_education_markdown_uses_canonical_sources():
    from open_fdd.architecture.education_fc1 import (
        fc1_education_markdown,
        fc1_education_sql_display,
        fc1_pandas_equation_display,
    )

    sql = fc1_education_sql_display()
    assert "{{" not in sql and "mode_stable" in sql and "raw_fault" in sql
    assert "29.8608" in sql or "EPS_DSP" not in sql
    py = fc1_pandas_equation_display()
    assert "mode_stable(d)" in py and "run_proof_ok" in py and "def fc1(" not in py
    md = fc1_education_markdown()
    assert sql in md and py in md
    assert "{{>" not in md


def test_education_notebook_has_no_template_markers():
    pytest.importorskip("nbformat")
    import nbformat

    nb = nbformat.read(ROOT / "examples/notebooks/rdf_to_fault_detection.ipynb", as_version=4)
    text = "\n".join(c.source for c in nb.cells)
    assert "{{>" not in text
    assert "{{REQUIRE_RUN_PROOF}}" not in text
    assert "{{EPS_" not in text


def test_education_notebook_matches_generator_sources():
    pytest.importorskip("nbformat")
    import importlib.util
    import nbformat

    spec = importlib.util.spec_from_file_location(
        "build_rdf_education_notebook",
        ROOT / "scripts/build_rdf_education_notebook.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    generated = mod.build_notebook()
    committed = nbformat.read(ROOT / "examples/notebooks/rdf_to_fault_detection.ipynb", as_version=4)
    assert [c.source for c in generated.cells] == [c.source for c in committed.cells]


def test_every_shipped_permanent_table_is_listed(monkeypatch):
    """The optional root-cause table was shipped without being in the inventory."""
    from open_fdd.architecture import scorecard

    report = scorecard.evaluate_scorecard()
    assert report.criteria[1]
    assert report.inventory["optional_extension_tables"] == ["fdd.rca_fault_link"]
    manifest = scorecard.load_manifest()
    monkeypatch.setattr(scorecard, "load_manifest", lambda: {**manifest, "optional_extensions": {}})
    report = scorecard.evaluate_scorecard()
    assert not report.criteria[1]
    assert any("fdd.rca_fault_link" in problem for problem in report.problems)
