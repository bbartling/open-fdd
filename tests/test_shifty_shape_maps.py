"""Shifty ResultDatabase spike for #2016 (test-only, ontology-align extra)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest

from open_fdd.binding.turtle import read_turtle
from open_fdd.ontology_audit import shape_maps as sm

pytest.importorskip("shifty")


def _open_spike_db(tmp_path: Path, model: Path | None = None, shapes: Path | None = None):
    model_path = model or sm.spike_data_paths()[0]
    shapes_path = shapes or sm.spike_data_paths()[1]
    db_path = sm.refresh_result_database(model_path, shapes_path, tmp_path / "spike.sqlite")
    conn = sqlite3.connect(db_path)
    return conn, db_path, sm.point_timeseries_map(model_path), model_path, shapes_path


@pytest.mark.parametrize("rule_id", ["FC1", "FC3", "VAV-1"])
def test_required_bindings_match_catalog_on_contract(rule_id, tmp_path):
    model_path, _ = sm.spike_data_paths()
    model = read_turtle(model_path)
    conn, _, ts_map, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE[rule_id]
    from open_fdd.binding.model import load_catalog

    cat = load_catalog()
    rule = next(r for r in cat["rules"] if r["id"] == rule_id)
    required = list(rule.get("required_roles") or [])
    catalog = sm.catalog_rule_bindings(model, rule_id, catalog=cat)
    cat_by_iri = {sm.equip_focus_iri(e): {r: catalog[e].get(r) for r in required} for e in catalog}
    shifty = sm.bindings_from_shape_table(conn, table, required, ts_map=ts_map)
    sm.assert_binding_matrix(rule_id, cat_by_iri, shifty, required_roles=required)


@pytest.mark.parametrize("rule_id", ["FC1", "FC3", "VAV-1"])
def test_missing_required_diagnostics_full_matrix(rule_id, tmp_path):
    model_path, _ = sm.spike_data_paths()
    model = read_turtle(model_path)
    conn, _, _, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE[rule_id]
    from open_fdd.binding.model import load_catalog

    rule = next(r for r in load_catalog()["rules"] if r["id"] == rule_id)
    required = set(rule.get("required_roles") or [])
    cat_miss = sm.catalog_missing_required(model, rule_id)
    shy_miss: dict[str, list[str]] = {}
    for focus, field in sm.missing_required_from_db(conn, table):
        shy_miss.setdefault(sm.focus_local_id(focus), []).append(field)
    focuses = {sm.focus_local_id(f) for f in sm.shape_table_focus_iris(conn, table)}
    for equip in sorted(focuses):
        cat_gap = set(cat_miss.get(equip, []))
        shy_gap = set(shy_miss.get(equip, []))
        contract_roles = {
            role
            for (rid, eq, role), _spec in sm.CATALOG_VS_SHIFTY_BINDING_CONTRACT.items()
            if rid == rule_id and eq == equip
        }
        if rule_id == "FC3" and equip == "ahu-fc3-dup-oat":
            focus = sm.equip_focus_iri(equip)
            assert sm.conforms_by_focus(conn, table)[focus] is False
            assert (focus, "outdoor_air_intake_temperature", 2) in sm.binding_ambiguity(conn, table)
            assert shy_gap & required == set()
            assert cat_gap & required == set()
            continue
        if contract_roles:
            if rule_id == "FC1" and equip == "ahu-fc1-missing":
                assert shy_gap & required == {"discharge_air_static_pressure"}
                assert cat_gap & required == set()
            else:
                assert shy_gap & required, (equip, shy_gap)
                assert not (contract_roles & cat_gap), (equip, cat_gap, contract_roles)
            continue
        assert shy_gap & required == cat_gap & required, (equip, shy_gap, cat_gap)


def test_fc1_missing_pressure_shifty_blocks_assessment(tmp_path):
    conn, _, _, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    focus = sm.equip_focus_iri("ahu-fc1-missing")
    conforms = sm.conforms_by_focus(conn, table)[focus]
    assert conforms is False
    miss = {
        field
        for f, field in sm.missing_required_from_db(conn, table)
        if sm.focus_local_id(f) == "ahu-fc1-missing"
    }
    assert "discharge_air_static_pressure" in miss


def test_fc3_dup_oat_null_column_blocks_assessment(tmp_path):
    conn, _, _, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC3"]
    focus = sm.equip_focus_iri("ahu-fc3-dup-oat")
    row = conn.execute(
        f'SELECT outdoor_air_intake_temperature, v.conforms FROM "{table}" s '
        "JOIN _shifty_result_validation v USING (result_id) WHERE s.focus LIKE ?",
        (f"%{focus}%",),
    ).fetchone()
    assert row[0] is None
    assert row[1] == 0
    assert (focus, "outdoor_air_intake_temperature", 2) in sm.binding_ambiguity(conn, table)


def test_rule_readiness_helper_matches_grouped_sql(tmp_path):
    from open_fdd.binding.model import load_catalog

    conn, _, _, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = set(rule.get("required_roles") or [])
    rows = sm.rule_readiness_rows(conn, "FC1")
    sql = sm.RULE_READINESS_SQL.format(shape_table=table)
    raw = conn.execute(sql).fetchall()
    assert len(raw) == len(rows)
    by_iri = {r.focus_iri: r for r in rows}
    for focus_iri, conforms, miss_csv in raw:
        firi = sm.normalize_iri(focus_iri)
        row = by_iri[firi]
        miss = tuple(sorted(x for x in (miss_csv or "").split(",") if x in required))
        assert bool(conforms) == row.conforms
        assert miss == row.missing_roles


def test_refresh_timing_is_interactive(tmp_path):
    model, shapes = sm.spike_data_paths()
    t0 = time.perf_counter()
    sm.refresh_result_database(model, shapes, tmp_path / "timing.sqlite")
    elapsed = time.perf_counter() - t0
    assert elapsed < 2.0, f"refresh took {elapsed:.2f}s on spike fixture"


def test_two_site_collision_keeps_distinct_focus_iris(tmp_path):
    conn, _, ts_map, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    required = ["discharge_air_static_pressure"]
    shifty = sm.bindings_from_shape_table(conn, table, required, ts_map=ts_map)
    east = sm.equip_focus_iri("ahu-collision-east")
    west = sm.equip_focus_iri("ahu-collision-west")
    assert shifty.get(east) == {"discharge_air_static_pressure": "ts-dsp-collision-east"}
    assert shifty.get(west) == {"discharge_air_static_pressure": "ts-dsp-collision-west"}


def test_fc3_optional_role_absence_does_not_break_conforms(tmp_path):
    """Optional ``supply_fan_operating_status`` is not a shape column; required slots still conform on full AHU."""
    conn, _, _, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC3"]
    focus = sm.equip_focus_iri("ahu-fc3-full")
    assert sm.conforms_by_focus(conn, table).get(focus) is True


def test_refresh_after_removing_binding_drops_role(tmp_path):
    model_path, shapes = sm.spike_data_paths()
    text = model_path.read_text(encoding="utf-8")
    stripped = text.replace(
        "local:pt-dsp-full a phIoT:point ;\n"
        "    rdfs:label \"DSP\" ;\n"
        "    ph:hasTag phIoT:point, phIoT:sensor, phIoT:discharge, phScience:air, phScience:pressure, phIoT:his, phIoT:cur ;\n"
        "    phIoT:siteRef local:site1 ;\n"
        "    phIoT:equipRef local:ahu-fc1-full ;\n"
        "    local:ofddRole \"discharge_air_static_pressure\" ;\n"
        "    qudt:hasUnit unit:PA ;\n"
        "    ref:hasExternalReference [ ref:hasTimeseriesId \"ts-dsp-full\" ] .\n\n",
        "",
    )
    edited = tmp_path / "model-trim.ttl"
    edited.write_text(stripped, encoding="utf-8")
    db_path = tmp_path / "same.sqlite"
    sm.refresh_result_database(model_path, shapes, db_path)
    conn = sqlite3.connect(db_path)
    full_focus = sm.equip_focus_iri("ahu-fc1-full")
    before = sm.bindings_from_shape_table(
        conn,
        sm.RULE_SHAPE_TABLE["FC1"],
        ["discharge_air_static_pressure"],
        ts_map=sm.point_timeseries_map(model_path),
    )
    assert before[full_focus]["discharge_air_static_pressure"] == "ts-dsp-full"
    conn.close()
    sm.refresh_result_database(edited, shapes, db_path)
    conn = sqlite3.connect(db_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    try:
        after = sm.bindings_from_shape_table(
            conn,
            table,
            ["discharge_air_static_pressure"],
            ts_map=sm.point_timeseries_map(edited),
        )
        assert after[full_focus]["discharge_air_static_pressure"] is None
        row = conn.execute(
            f'SELECT discharge_air_static_pressure FROM "{table}" WHERE focus LIKE ?',
            (f"%{full_focus}%",),
        ).fetchone()
        assert row is not None and row[0] is None
    finally:
        conn.close()


def test_fc1_cross_site_same_local_id_no_false_merge():
    """Complementary site bindings must not merge on local equip id (Codex #2096)."""
    duckdb = pytest.importorskip("duckdb")
    site_a = "urn:site-a/ahu-1"
    site_b = "urn:site-b/ahu-1"
    bindings = [
        (site_a, "discharge_air_static_pressure", "ts-dsp-full"),
        (site_b, "discharge_air_static_pressure_setpoint", "ts-dsp-sp-full"),
        (site_b, "supply_fan_speed_command", "ts-vfd-full"),
    ]
    series = sm.spike_fc1_point_series(fault=True)
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_load_history_from_bindings(con, bindings, series)
    hours = sm.duckdb_fc1_fault_hours(con)
    con.close()
    assert set(hours) == {site_a, site_b}
    assert hours[site_a] is None
    assert hours[site_b] is None


def test_fc1_sensors_only_nonconforming_not_assessed(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from open_fdd.binding.model import load_catalog

    model_path, shapes = sm.spike_data_paths()
    db_path = sm.refresh_result_database(model_path, shapes, tmp_path / "spike.sqlite")
    ts_map = sm.point_timeseries_map(model_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    sensors_only = sm.equip_focus_iri("ahu-fc1-sensors-only")
    conn = sqlite3.connect(db_path)
    assert sm.conforms_by_focus(conn, table)[sensors_only] is False
    conn.close()
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_attach_sqlite_readonly(con, db_path)
    assessment = sm.duckdb_fc1_shifty_assessment(
        con, table, required, ts_map, sm.spike_fc1_point_series(fault=True)
    )
    hist = sm.duckdb_history_equipment_ids(con)
    con.close()
    assert sm.equip_focus_iri("ahu-fc1-full") in hist
    assert sensors_only not in hist
    by_id = {row["equipment_id"]: row for row in assessment}
    assert by_id[sensors_only]["assessment"] == "NOT_ASSESSED"
    assert by_id[sensors_only]["fault_hours"] is None


def test_point_timeseries_map_rejects_two_ids_on_one_reference(tmp_path):
    model_path, _ = sm.spike_data_paths()
    text = model_path.read_text(encoding="utf-8")
    dup = text.replace(
        'ref:hasExternalReference [ ref:hasTimeseriesId "ts-dsp-full" ]',
        'ref:hasExternalReference [\n'
        '    ref:hasTimeseriesId "ts-dsp-full" ;\n'
        '    ref:hasTimeseriesId "ts-other"\n'
        " ]",
        1,
    )
    bad = tmp_path / "dup-one-ref.ttl"
    bad.write_text(dup, encoding="utf-8")
    with pytest.raises(sm.PointTimeseriesConflictError):
        sm.point_timeseries_map(bad)


def test_point_timeseries_map_rejects_duplicate_historian_ids(tmp_path):
    model_path, _ = sm.spike_data_paths()
    text = model_path.read_text(encoding="utf-8")
    dup = text.replace(
        'ref:hasExternalReference [ ref:hasTimeseriesId "ts-dsp-full" ]',
        'ref:hasExternalReference [ ref:hasTimeseriesId "ts-dsp-full" ] ;\n'
        '    ref:hasExternalReference [ ref:hasTimeseriesId "ts-other" ]',
        1,
    )
    bad = tmp_path / "dup-historian.ttl"
    bad.write_text(dup, encoding="utf-8")
    with pytest.raises(sm.PointTimeseriesConflictError, match="ts-dsp-full"):
        sm.point_timeseries_map(bad)


def test_timeseries_for_point_no_cross_namespace_suffix():
    ts_map = sm.point_timeseries_map(sm.spike_data_paths()[0])
    foreign = "<urn:other-site/pt-dsp-full>"
    assert sm._timeseries_for_point(foreign, ts_map) is None


def test_fc1_empty_series_stays_not_assessed(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from open_fdd.binding.model import load_catalog

    model_path, shapes = sm.spike_data_paths()
    db_path = sm.refresh_result_database(model_path, shapes, tmp_path / "spike.sqlite")
    ts_map = sm.point_timeseries_map(model_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    required = list(
        next(r for r in load_catalog()["rules"] if r["id"] == "FC1").get("required_roles") or []
    )
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_attach_sqlite_readonly(con, db_path)
    assessment = sm.duckdb_fc1_shifty_assessment(con, table, required, ts_map, {})
    con.close()
    full = sm.equip_focus_iri("ahu-fc1-full")
    row = next(r for r in assessment if r["equipment_id"] == full)
    assert row["assessment"] == "NOT_ASSESSED"
    assert row["fault_hours"] is None


def test_duckdb_fc1_end_to_end_from_shifty_bindings(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    from open_fdd.binding.model import load_catalog

    model_path, shapes = sm.spike_data_paths()
    model = read_turtle(model_path)
    db_path = sm.refresh_result_database(model_path, shapes, tmp_path / "spike.sqlite")
    ts_map = sm.point_timeseries_map(model_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    cat = sm.catalog_rule_bindings(model, "FC1")

    series = sm.spike_fc1_point_series(fault=True)
    catalog_rows = sm.binding_rows_from_map(
        {sm.equip_focus_iri(e): v for e, v in cat.items()},
        by_focus_iri=True,
    )

    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_attach_sqlite_readonly(con, db_path)
    with pytest.raises(duckdb.CatalogException):
        sm.duckdb_binding_rows_from_attached_shy(con, table, required, ts_map, shy_catalog="not_attached")
    assessment = sm.duckdb_fc1_shifty_assessment(con, table, required, ts_map, series)
    hist_after_shy = sm.duckdb_history_equipment_ids(con)
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    assert full_iri in hist_after_shy
    assert sm.equip_focus_iri("ahu-fc1-sensors-only") not in hist_after_shy
    sm.duckdb_load_history_from_bindings(con, catalog_rows, series)
    baseline = sm.duckdb_fc1_fault_hours(con)
    con.close()

    by_id = {row["equipment_id"]: row for row in assessment}
    full = sm.equip_focus_iri("ahu-fc1-full")
    missing = sm.equip_focus_iri("ahu-fc1-missing")
    sensors_only = sm.equip_focus_iri("ahu-fc1-sensors-only")
    assert baseline[full] is not None and baseline[full] > 0
    assert by_id[full]["assessment"] == "ASSESSED"
    assert by_id[full]["fault_hours"] == pytest.approx(baseline[full], abs=0.02)
    assert by_id[missing]["assessment"] == "NOT_ASSESSED"
    assert by_id[missing]["fault_hours"] is None
    assert by_id[sensors_only]["assessment"] == "NOT_ASSESSED"
    assert by_id[sensors_only]["fault_hours"] is None
