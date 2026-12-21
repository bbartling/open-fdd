"""Generic three-path FC1 independent consumer demo (synthetic historian, #2119)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from open_fdd.ontology_audit import shape_maps as sm


@dataclass(frozen=True)
class Fc1Result:
    equipment_id: str
    fault_hours: float | None
    path: str


def _fault_hours_from_rows(rows: list[dict[str, Any]], equipment_id: str) -> float | None:
    for row in rows:
        if str(row.get("equipment_id")) == equipment_id:
            fh = row.get("fault_hours")
            return None if fh is None else float(fh)
    return None


def path_a_standalone_sql(
    series: Mapping[str, Any],
    bindings: list[tuple[str, str, str | None]],
    *,
    equipment_id: str,
) -> Fc1Result:
    """Path A: DuckDB + pack SQL only (0 permanent Open-FDD tables)."""
    duckdb = __import__("duckdb")
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_load_history_from_bindings(con, bindings, series)
    fh = sm.duckdb_fc1_fault_hours(con).get(equipment_id)
    con.close()
    return Fc1Result(equipment_id, fh, "standalone_sql")


def path_b_pandas(series: Mapping[str, Any], bindings: list[tuple[str, str, str | None]], *, equipment_id: str) -> Fc1Result:
    """Path B: pandas rule twin via open_fdd (0 permanent Open-FDD tables)."""
    import pandas as pd

    from open_fdd.rules.cookbook_catalog import RULES
    from open_fdd.rules.runner import run_cookbook_rule

    duckdb = __import__("duckdb")
    con = duckdb.connect()
    sm.duckdb_load_history_from_bindings(con, bindings, series)
    frame = con.execute(
        "SELECT * FROM history WHERE equipment_id = ? ORDER BY timestamp_utc",
        [equipment_id],
    ).df()
    con.close()
    if frame.empty:
        return Fc1Result(equipment_id, None, "pandas")
    frame = frame.set_index(pd.to_datetime(frame.pop("timestamp_utc"), utc=True))
    rule = next(r for r in RULES if r.id == "FC1")
    poll = 300.0
    result = run_cookbook_rule(
        rule,
        frame,
        equipment_id=equipment_id,
        equipment_kind="ahu",
        poll_seconds=poll,
        require_operational_gates=False,
        skip_weather_merge=True,
    )
    return Fc1Result(equipment_id, result.fault_hours, "pandas")


def path_c_rdf_shacl_shifty(
    tmp_sqlite: Path,
    model_path: Path,
    shapes_path: Path,
    series: Mapping[str, Any],
    *,
    equipment_id: str,
    site_id: str = "generic-site-1",
) -> Fc1Result:
    """Path C: Shifty → portable ``fdd.rdf_*`` projection → FC1 (no runtime SQLite reads for math)."""
    import sqlite3

    from open_fdd.architecture.gate0_adapter import apply_persistent_ddl, fc1_from_projection, upsert_gate0_from_shifty
    from open_fdd.binding.model import load_catalog

    duckdb = __import__("duckdb")
    shy_path = sm.refresh_result_database(model_path, shapes_path, tmp_sqlite)
    ts_map = sm.point_timeseries_map(model_path)
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    table = sm.RULE_SHAPE_TABLE["FC1"]
    shy_conn = sqlite3.connect(shy_path)
    con = duckdb.connect()
    try:
        apply_persistent_ddl(con)
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=table,
            rule_id="FC1",
            site_id=site_id,
            required_roles=required,
            ts_map=ts_map,
            model_path=model_path,
            shapes_path=shapes_path,
            shape_local_name="Fc1Shape",
        )
        shy_conn.close()
        shy_conn = None
        assessment = fc1_from_projection(
            con,
            site_id=site_id,
            equipment_uri=equipment_id,
            computation_id="FC1",
            required_roles=required,
            series=series,
        )
        if assessment.get("assessment") != "ASSESSED":
            return Fc1Result(equipment_id, None, "rdf_shacl")
        return Fc1Result(equipment_id, assessment.get("fault_hours"), "rdf_shacl")
    finally:
        if shy_conn is not None:
            shy_conn.close()
        con.close()


def run_three_path_fc1_demo(tmp_dir: Path, *, fault: bool = True) -> dict[str, Fc1Result]:
    """Execute FC1 on the spike model for ahu-fc1-full across paths A/B/C."""
    model_path, shapes_path = sm.spike_data_paths()
    from open_fdd.binding.turtle import read_turtle

    model = read_turtle(model_path)
    cat = sm.catalog_rule_bindings(model, "FC1")
    full_iri = sm.equip_focus_iri("ahu-fc1-full")
    bindings = sm.binding_rows_from_map({full_iri: cat["ahu-fc1-full"]}, by_focus_iri=True)
    series = sm.spike_fc1_point_series(fault=fault)
    sqlite_path = tmp_dir / "shy.sqlite"
    a = path_a_standalone_sql(series, bindings, equipment_id=full_iri)
    b = path_b_pandas(series, bindings, equipment_id=full_iri)
    c = path_c_rdf_shacl_shifty(sqlite_path, model_path, shapes_path, series, equipment_id=full_iri)
    return {"A": a, "B": b, "C": c}
