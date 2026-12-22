"""Generic FC1 independent consumer demo (synthetic historian, #2119)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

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


def _history_rows_for_datafusion(con) -> list[dict]:
    rows = con.execute("SELECT * FROM history ORDER BY equipment_id, timestamp_utc").fetchall()
    cols = [d[0] for d in con.description]
    out: list[dict[str, Any]] = []
    for row in rows:
        rec: dict[str, Any] = {}
        for col, val in zip(cols, row, strict=True):
            if col == "timestamp_utc":
                if val is not None and hasattr(val, "timestamp"):
                    aware = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
                    rec["ts"] = int(aware.timestamp() * 1000)
                else:
                    rec["ts"] = val
            elif val is None:
                rec[col] = None
            elif isinstance(val, (int, float)):
                rec[col] = float(val)
            else:
                rec[col] = val
        out.append(rec)
    return out


def _minimal_parity_dataset(history: list[dict[str, Any]], *, equipment_id: str) -> Any:
    from open_fdd.parity.dataset import Dataset, history_columns

    return Dataset(
        seed=0,
        equips=1,
        days=1,
        profile="basic",
        step_seconds=300,
        history_columns=history_columns(),
        history=history,
        weather=[],
        authorized_series=[],
        series=[],
        equipment=[{"equipment_id": equipment_id}],
        utility_monthly=[],
        utility_interval=[],
        model={},
        role_map={},
        units={},
    )


def path_d_datafusion(
    series: Mapping[str, Any],
    bindings: list[tuple[str, str, str | None]],
    *,
    equipment_id: str,
    constants: Mapping[str, float] | None = None,
) -> Fc1Result:
    """Path D: Apache DataFusion on the shipped FC1 pack SQL (same bindings window as SQL/pandas)."""
    from open_fdd.notebook import datafusion as dfleg
    from open_fdd.parity.datafusion_adapter import DataFusionAdapter

    if not dfleg.available():
        raise RuntimeError("DataFusion extra required (pip install open-fdd[datafusion])")

    duckdb = __import__("duckdb")
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    const = dict(constants) if constants else None
    sm.duckdb_load_history_from_bindings(con, bindings, series, constants=const)
    history = _history_rows_for_datafusion(con)
    con.close()

    ds = _minimal_parity_dataset(history, equipment_id=equipment_id)
    adapter = DataFusionAdapter()
    try:
        adapter.load(ds)
        rows = adapter.run(rule_ids=["FC1"]).get("FC1") or []
    finally:
        adapter.close()
    fh = _fault_hours_from_rows(rows, equipment_id)
    return Fc1Result(equipment_id, fh, "datafusion")


def assert_fc1_engine_parity(
    sql_h: float | None,
    py_h: float | None,
    rd_h: float | None,
    df_h: float | None,
    *,
    tol: float = 0.05,
) -> None:
    """Require SQL, pandas, DataFusion, and RDF-binding-path fault_hours to agree (finite values)."""
    labels = (
        ("SQL", sql_h),
        ("pandas", py_h),
        ("RDF binding path", rd_h),
        ("DataFusion", df_h),
    )
    finite: dict[str, float] = {}
    for name, val in labels:
        if val is None or not math.isfinite(float(val)):
            raise AssertionError(f"{name} must return a finite fault_hours (got {val!r})")
        finite[name] = float(val)
    base = finite["SQL"]
    for name in ("pandas", "RDF binding path", "DataFusion"):
        other = finite[name]
        if abs(base - other) > tol:
            raise AssertionError(
                f"FC1 fault_hours mismatch: SQL={base}, {name}={other} (Δ {base - other})"
            )


def _fc1_pandas_fault_hours_on_bindings(
    series: Mapping[str, Any],
    bindings: Sequence[tuple[str, str, str | None]],
    *,
    equipment_id: str,
    params_by_rule: Mapping[str, Mapping[str, float]] | None = None,
) -> float:
    import pandas as pd

    from open_fdd.rules.cookbook_catalog import RULES
    from open_fdd.rules.runner import run_cookbook_rule

    duckdb = __import__("duckdb")
    con = duckdb.connect()
    sm.duckdb_load_history_from_bindings(
        con,
        bindings,
        series,
        constants={"operating_status": 1.0, "supply_fan_command": 1.0},
        omit_run_proof_defaults=("supply_fan_operating_status",),
    )
    frame = con.execute(
        "SELECT * FROM history WHERE equipment_id = ? ORDER BY timestamp_utc",
        [equipment_id],
    ).df()
    con.close()
    if frame.empty:
        raise AssertionError("mode-delay control expected history rows")
    frame = frame.set_index(pd.to_datetime(frame.pop("timestamp_utc"), utc=True))
    rule = next(r for r in RULES if r.id == "FC1")
    result = run_cookbook_rule(
        rule,
        frame,
        equipment_id=equipment_id,
        equipment_kind="ahu",
        poll_seconds=300.0,
        params_by_rule=dict(params_by_rule or {}),
        require_operational_gates=False,
        skip_weather_merge=True,
    )
    if result.fault_hours is None:
        raise AssertionError("mode-delay control expected assessable fault_hours")
    return float(result.fault_hours)


def fc1_mode_delay_negative_control(
    bindings: Sequence[tuple[str, str, str | None]],
    *,
    equipment_id: str,
    stable_hours: float | None = None,
) -> float:
    """On a fan-restart spike, holdoff-enabled hours must be below a zero-delay twin on the same history."""
    restart_series = sm.spike_fc1_fan_restart_series(fault=True)
    extra = list(bindings) + [
        (equipment_id, "supply_fan_operating_status", "ts-fan-status-restart"),
    ]
    duckdb = __import__("duckdb")
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_load_history_from_bindings(
        con,
        extra,
        restart_series,
        constants={"operating_status": 1.0, "supply_fan_command": 1.0},
        omit_run_proof_defaults=("supply_fan_operating_status",),
    )
    hours = sm.duckdb_fc1_fault_hours(con).get(equipment_id)
    frame = con.execute(
        "SELECT * FROM history WHERE equipment_id = ? ORDER BY timestamp_utc",
        [equipment_id],
    ).df()
    con.close()
    if hours is None:
        raise AssertionError("mode-delay negative control expected assessable fault_hours")
    no_delay = _fc1_pandas_fault_hours_on_bindings(
        restart_series,
        extra,
        equipment_id=equipment_id,
        params_by_rule={"FC1": {"mode_delay_min": 0.0, "startup_delay_min": 0.0}},
    )
    if hours >= no_delay:
        raise AssertionError(
            f"expected mode-delay holdoff to reduce fault_hours ({hours} vs zero-delay {no_delay})"
        )
    # Sample-level: after restart, mode_stable must suppress raw-fault intervals (not only fan-off gating).
    import pandas as pd

    from open_fdd.architecture.education_fc1 import fc1_notebook_tuning_fractions, fc1_pandas_params_from_catalog
    from open_fdd.notebook.render import parameters
    from open_fdd.rules.cookbook_catalog import FAN_ON_MIN, _fc1_mode_stable, fan_on_mask, norm_cmd
    from open_fdd.rules.mode_delay import resolve_mode_delay_params

    idx = pd.to_datetime(frame.pop("timestamp_utc"), utc=True)
    frame = frame.set_index(idx)
    poll = 300.0
    tuning = {k: v["default"] for k, v in parameters("FC1").items()}
    err, fan_hi = fc1_notebook_tuning_fractions(tuning)
    delay_params = resolve_mode_delay_params(
        {**fc1_pandas_params_from_catalog(tuning), "poll_seconds": poll}
    )
    stable = _fc1_mode_stable(frame, delay_params, poll)
    fan_on = fan_on_mask(frame) > FAN_ON_MIN
    speed = norm_cmd(frame["supply_fan_speed_command"])
    raw = (
        frame["discharge_air_static_pressure"].notna()
        & frame["discharge_air_static_pressure_setpoint"].notna()
        & (frame["discharge_air_static_pressure"] < frame["discharge_air_static_pressure_setpoint"] - err)
        & fan_on
        & (speed >= fan_hi)
    ).fillna(False)
    if not (raw & ~stable).any():
        raise AssertionError("mode-delay holdoff did not suppress any raw-fault sample")
    return float(hours)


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
