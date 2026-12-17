"""Shifty ResultDatabase spike for #2016 (test-only, ontology-align extra)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest

from open_fdd.binding.turtle import read_turtle
from open_fdd.ontology_audit import shape_maps as sm

pytest.importorskip("shifty")


def _open_spike_db(tmp_path: Path) -> tuple[sqlite3.Connection, Path, dict[str, str]]:
    model, shapes = sm.spike_data_paths()
    db_path = sm.refresh_result_database(model, shapes, tmp_path / "spike.sqlite")
    conn = sqlite3.connect(db_path)
    return conn, db_path, sm.point_timeseries_map(model)


@pytest.mark.parametrize("rule_id", ["FC1", "FC3", "VAV-1"])
def test_shifty_bindings_match_catalog_on_spike_fixture(rule_id, tmp_path):
    model_path, _ = sm.spike_data_paths()
    model = read_turtle(model_path)
    conn, _, ts_map = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE[rule_id]
    from open_fdd.binding.model import load_catalog

    cat = load_catalog()
    rule = next(r for r in cat["rules"] if r["id"] == rule_id)
    roles = list(rule.get("required_roles") or [])
    catalog = sm.catalog_rule_bindings(model, rule_id, catalog=cat)
    shifty = sm.bindings_from_shape_table(conn, table, roles, ts_map=ts_map)
    golden = {"FC1": ["ahu-fc1-full"], "FC3": ["ahu-fc3-full"], "VAV-1": ["vav-1"]}[rule_id]
    for equip in golden:
        cat_roles = catalog[equip]
        assert len({cat_roles[r] for r in roles if r in cat_roles}) == len([r for r in roles if r in cat_roles])
        for role in roles:
            assert shifty[equip].get(role) == cat_roles.get(role)


# Catalog marker scoring can satisfy a role without an explicit ofddRole on that slot.
KNOWN_SHY_ONLY_MISSING: dict[str, dict[str, list[str]]] = {
    "FC1": {"ahu-fc1-missing": ["discharge_air_static_pressure"]},
}


@pytest.mark.parametrize("rule_id", ["FC1", "FC3", "VAV-1"])
def test_missing_required_roles_match_catalog(rule_id, tmp_path):
    model_path, _ = sm.spike_data_paths()
    model = read_turtle(model_path)
    conn, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE[rule_id]
    cat_miss = sm.catalog_missing_required(model, rule_id)
    shy_miss: dict[str, list[str]] = {}
    for equip, field in sm.missing_required_from_db(conn, table):
        shy_miss.setdefault(equip, []).append(field)
    for equip, fields in cat_miss.items():
        assert sorted(shy_miss.get(equip, [])) == sorted(fields)
    expected_shy_only = KNOWN_SHY_ONLY_MISSING.get(rule_id, {})
    shy_only = {equip: sorted(fields) for equip, fields in shy_miss.items() if equip not in cat_miss}
    assert shy_only == {equip: sorted(fields) for equip, fields in expected_shy_only.items()}


def test_duplicate_oat_is_ambiguous_in_shifty(tmp_path):
    conn, _, _ = _open_spike_db(tmp_path)
    amb = sm.binding_ambiguity(conn, sm.RULE_SHAPE_TABLE["FC3"])
    assert ("ahu-fc3-dup-oat", "outdoor_air_intake_temperature", 2) in amb


def test_rule_readiness_sql_and_pandas_twin_agree(tmp_path):
    conn, _, _ = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    rows = sm.rule_readiness_rows(conn, "FC1")
    sql = sm.RULE_READINESS_SQL.format(shape_table=table)
    raw = conn.execute(sql).fetchall()
    assert len(raw) == len(rows)
    for (_, conforms, miss_csv), row in zip(raw, rows):
        miss = tuple(sorted(x for x in (miss_csv or "").split(",") if x))
        assert bool(conforms) == row.conforms
        assert miss == row.missing_roles


def test_refresh_timing_is_interactive(tmp_path):
    model, shapes = sm.spike_data_paths()
    t0 = time.perf_counter()
    sm.refresh_result_database(model, shapes, tmp_path / "timing.sqlite")
    elapsed = time.perf_counter() - t0
    assert elapsed < 2.0, f"refresh took {elapsed:.2f}s on spike fixture"


def test_duckdb_attaches_sqlite_result_db(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    _, db_path, ts_map = _open_spike_db(tmp_path)
    table = sm.RULE_SHAPE_TABLE["FC1"]
    con = duckdb.connect()
    con.execute(f"ATTACH '{db_path}' AS shy (TYPE sqlite, READ_ONLY)")
    rows = con.execute(
        f"""
        SELECT s.focus, s.supply_fan_speed_command
        FROM shy."{table}" AS s
        JOIN shy._shifty_result_validation AS v USING (result_id)
        WHERE v.conforms = 1
        """
    ).fetchall()
    assert rows
    # Bound VFD command resolves to the same history id the catalog binder uses.
    model = read_turtle(sm.spike_data_paths()[0])
    catalog = sm.catalog_rule_bindings(model, "FC1")["ahu-fc1-full"]["supply_fan_speed_command"]
    focus, nt = rows[0]
    assert "ahu-fc1-full" in focus
    assert sm._nt_to_timeseries(nt, ts_map) == catalog
    con.close()
