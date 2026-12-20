"""Three-engine parity for RDF analytics pilots (pandas reference vs DuckDB SQL)."""
from __future__ import annotations

import math

import duckdb
import pandas as pd
import pytest

from open_fdd.rdf_analytics.fixtures import SITE, insert_points_from_roles, load_pilot_core
from open_fdd.rdf_analytics.pilot_pandas import (
    economizer_design_context_pandas,
    mech_cooling_pct_rated_pandas,
    meter_equipment_rollup_pandas,
    run_hours_per_rated_kw_pandas,
)
from open_fdd.rdf_analytics.pilot_sql import (
    execute_sql,
    render_economizer_design_context,
    render_mech_cooling_pct_rated,
    render_meter_equipment_rollup_daily,
    render_motor_run_hours_per_rated_kw,
)

ENGINE = "duckdb"
GAP_MS = 300_000
T0 = 1_700_000_000_000
STEP = 300_000


def _samples(site: str, point_key: str, values: list[float]) -> list[tuple]:
    return [(site, point_key, T0 + i * STEP, v) for i, v in enumerate(values)]


@pytest.fixture()
def duck_conn():
    con = duckdb.connect(":memory:")
    yield con
    con.close()


def test_economizer_design_context_parity(duck_conn):
    eq = "ahu-1"
    roles = [
        (eq, "fan", "pk-fan"),
        (eq, "oat", "pk-oat"),
        (eq, "return_air_temperature", "pk-rat"),
        (eq, "mixed_air_temperature", "pk-mat"),
        (eq, "damper_position", "pk-damper"),
    ]
    points = insert_points_from_roles(SITE, roles)
    samples = _samples(SITE, "pk-fan", [0, 1, 1, 0, 1])
    design = [
        (SITE, eq, "design_supply_airflow", 12.5, None, "rdf_declared", "L-PER-SEC"),
        (SITE, eq, "min_oa_fraction", 0.2, None, "rdf_declared", "NUM"),
        (SITE, eq, "economizer_type", None, "dry_bulb_only", "rdf_declared", "TEXT"),
    ]
    validation = [(SITE, eq, "ECONOMIZER-METRICS", True, "ELIGIBLE", None)]
    load_pilot_core(
        duck_conn,
        ENGINE,
        points=points,
        samples=samples,
        design_params=design,
        validation_rows=validation,
    )
    sql = render_economizer_design_context(ENGINE, [(eq, "fan", "pk-fan")], site_id=SITE)
    sql_rows = execute_sql(duck_conn, ENGINE, sql)
    idx = pd.to_datetime([T0 + i * STEP for i in range(5)], unit="ms", utc=True)
    frame = pd.DataFrame({"fan": [0, 1, 1, 0, 1]}, index=idx)
    pd_rows = economizer_design_context_pandas(
        {eq: frame},
        roles,
        {
            eq: {
                "design_supply_airflow": 12.5,
                "min_oa_fraction": 0.2,
                "economizer_type": "dry_bulb_only",
            }
        },
        {eq: {"assessment_status": "ELIGIBLE", "reason_code": None}},
        max_gap_ms=GAP_MS,
    )
    assert len(sql_rows) == len(pd_rows) == 1
    s, p = sql_rows[0], pd_rows[0]
    assert s["equipment_id"] == p["equipment_id"] == eq
    assert math.isclose(s["fan_on_h"], p["fan_on_h"], rel_tol=0, abs_tol=1e-9)
    assert s["design_supply_airflow_lps"] == p["design_supply_airflow_lps"]
    assert s["economizer_type"] == p["economizer_type"]
    assert s["assessment_status"] == "ELIGIBLE"


def test_motor_run_hours_per_rated_kw_parity(duck_conn):
    eq = "ahu-1"
    role = "supply_fan_operating_status"
    points = [{"site_id": SITE, "point_key": "pk-motor", "equipment_id": eq, "role": role}]
    samples = _samples(SITE, "pk-motor", [0, 1, 1, 0])
    design = [(SITE, eq, "motor_rated_power", 7.5, None, "rdf_declared", "KiloW")]
    load_pilot_core(duck_conn, ENGINE, points=points, samples=samples, design_params=design)
    sql_rows = execute_sql(
        duck_conn,
        ENGINE,
        render_motor_run_hours_per_rated_kw(ENGINE, site_id=SITE, motor_role=role),
    )
    idx = pd.to_datetime([T0 + i * STEP for i in range(4)], unit="ms", utc=True)
    pd_row = run_hours_per_rated_kw_pandas(pd.Series([0, 1, 1, 0], index=idx), rated_kw=7.5, max_gap_ms=GAP_MS)
    assert len(sql_rows) == 1
    s = sql_rows[0]
    assert math.isclose(s["run_hours"], pd_row["run_hours"], rel_tol=0, abs_tol=1e-9)
    assert s["motor_rated_power_kw"] == 7.5
    assert math.isclose(s["run_hours_per_kw"], pd_row["run_hours_per_kw"], rel_tol=0, abs_tol=1e-9)


def test_mech_cooling_pct_rated_parity(duck_conn):
    eq = "rtu-1"
    role = "compressor_operating_status"
    points = [{"site_id": SITE, "point_key": "pk-comp", "equipment_id": eq, "role": role}]
    samples = _samples(SITE, "pk-comp", [0, 1, 1, 1, 0])
    design = [(SITE, eq, "rated_cooling_capacity", 55.0, None, "rdf_declared", "KiloW")]
    load_pilot_core(duck_conn, ENGINE, points=points, samples=samples, design_params=design)
    sql_rows = execute_sql(
        duck_conn,
        ENGINE,
        render_mech_cooling_pct_rated(ENGINE, site_id=SITE, proof_role=role),
    )
    idx = pd.to_datetime([T0 + i * STEP for i in range(5)], unit="ms", utc=True)
    pd_row = mech_cooling_pct_rated_pandas(pd.Series([0, 1, 1, 1, 0], index=idx), rated_kw=55.0, max_gap_ms=GAP_MS)
    s = sql_rows[0]
    assert math.isclose(s["cooling_on_h"], pd_row["cooling_on_h"], rel_tol=0, abs_tol=1e-9)
    assert math.isclose(s["cooling_on_h_per_kw_rated"], pd_row["cooling_on_h_per_kw_rated"], rel_tol=0, abs_tol=1e-9)


def test_meter_equipment_rollup_parity(duck_conn):
    meter = "meter-e01"
    equip = "chiller-1"
    points = [
        {"site_id": SITE, "point_key": "pk-kwh", "equipment_id": meter, "role": "electric_energy"},
    ]
    samples = _samples(SITE, "pk-kwh", [10.0, 12.0, 15.5])
    topology = [(SITE, meter, equip, "meters", "electric", "brick_feeds")]
    load_pilot_core(
        duck_conn,
        ENGINE,
        points=points,
        samples=samples,
        topology_rows=topology,
    )
    sql_rows = execute_sql(
        duck_conn,
        ENGINE,
        render_meter_equipment_rollup_daily(ENGINE, site_id=SITE, limit=10),
    )
    daily = pd.DataFrame(
        [
            {"equipment_id": meter, "day_ms": T0 - (T0 % 86_400_000), "delta_val": 5.5},
        ]
    )
    pd_out = meter_equipment_rollup_pandas(daily, [(meter, equip)])
    assert len(sql_rows) >= 1
    assert sql_rows[0]["equipment_id"] == equip
    assert math.isclose(float(sql_rows[0]["served_energy_delta"]), float(pd_out.iloc[0]["served_energy_delta"]))
