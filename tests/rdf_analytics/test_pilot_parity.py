"""Engine parity for RDF analytics pilots (pandas reference vs portable SQL)."""
from __future__ import annotations

import math
import sqlite3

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

# Generic synthetic 223P focus IRIs (conformance bundle style; no site-specific labels).
AHU = "http://data.ashrae.org/standard223#Instance/ahu-synth-01"
RTU = "http://data.ashrae.org/standard223#Instance/rtu-synth-01"
METER = "http://data.ashrae.org/standard223#Instance/meter-electric-synth-01"
CHILLER = "http://data.ashrae.org/standard223#Instance/chiller-synth-01"

GAP_MS = 300_000
T0 = 1_700_000_000_000
STEP = 300_000


def _samples(site: str, point_key: str, values: list[float]) -> list[tuple]:
    return [(site, point_key, T0 + i * STEP, v) for i, v in enumerate(values)]


@pytest.fixture(params=["duckdb", "sqlite"])
def engine_conn(request):
    if request.param == "duckdb":
        con = duckdb.connect(":memory:")
        yield con, "duckdb"
        con.close()
    else:
        con = sqlite3.connect(":memory:")
        yield con, "sqlite"
        con.close()


def test_economizer_design_context_parity(engine_conn):
    conn, engine = engine_conn
    roles = [
        (AHU, "fan", "synth:ref:supply-fan-status-01"),
    ]
    points = insert_points_from_roles(SITE, roles)
    samples = _samples(SITE, "synth:ref:supply-fan-status-01", [0, 1, 1, 0, 1])
    design = [
        (SITE, AHU, "design_supply_airflow", 12.5, None, "rdf_declared", "L-PER-SEC"),
        (SITE, AHU, "min_oa_fraction", 0.2, None, "rdf_declared", "NUM"),
        (SITE, AHU, "economizer_type", None, "dry_bulb_only", "rdf_declared", "TEXT"),
    ]
    validation = [(SITE, AHU, "ECONOMIZER-METRICS", True, "ELIGIBLE", None)]
    load_pilot_core(
        conn,
        engine,
        points=points,
        samples=samples,
        design_params=design,
        validation_rows=validation,
    )
    sql = render_economizer_design_context(engine, roles, site_id=SITE)
    sql_rows = execute_sql(conn, engine, sql)
    idx = pd.to_datetime([T0 + i * STEP for i in range(5)], unit="ms", utc=True)
    frame = pd.DataFrame({"fan": [0, 1, 1, 0, 1]}, index=idx)
    pd_rows = economizer_design_context_pandas(
        {AHU: frame},
        roles,
        {
            AHU: {
                "design_supply_airflow": 12.5,
                "min_oa_fraction": 0.2,
                "economizer_type": "dry_bulb_only",
            }
        },
        {AHU: {"assessment_status": "ELIGIBLE", "reason_code": None}},
        max_gap_ms=GAP_MS,
    )
    assert len(sql_rows) == len(pd_rows) == 1
    s, p = sql_rows[0], pd_rows[0]
    assert s["equipment_id"] == p["equipment_id"] == AHU
    assert math.isclose(s["fan_on_h"], p["fan_on_h"], rel_tol=0, abs_tol=1e-9)
    assert s["design_supply_airflow_lps"] == p["design_supply_airflow_lps"]
    assert s["economizer_type"] == p["economizer_type"]
    assert s["assessment_status"] == "ELIGIBLE"


def test_motor_run_hours_per_rated_kw_parity(engine_conn):
    conn, engine = engine_conn
    role = "supply_fan_operating_status"
    point_key = "synth:ref:supply-fan-status-01"
    points = [{"site_id": SITE, "point_key": point_key, "equipment_id": AHU, "role": role}]
    samples = _samples(SITE, point_key, [0, 1, 1, 0])
    design = [(SITE, AHU, "motor_rated_power", 7.5, None, "rdf_declared", "KiloW")]
    load_pilot_core(conn, engine, points=points, samples=samples, design_params=design)
    sql_rows = execute_sql(
        conn,
        engine,
        render_motor_run_hours_per_rated_kw(engine, site_id=SITE, motor_role=role),
    )
    idx = pd.to_datetime([T0 + i * STEP for i in range(4)], unit="ms", utc=True)
    pd_row = run_hours_per_rated_kw_pandas(pd.Series([0, 1, 1, 0], index=idx), rated_kw=7.5, max_gap_ms=GAP_MS)
    assert len(sql_rows) == 1
    s = sql_rows[0]
    assert s["equipment_id"] == AHU
    assert math.isclose(s["run_hours"], pd_row["run_hours"], rel_tol=0, abs_tol=1e-9)
    assert s["motor_rated_power_kw"] == 7.5
    assert math.isclose(s["run_hours_per_kw"], pd_row["run_hours_per_kw"], rel_tol=0, abs_tol=1e-9)


def test_mech_cooling_pct_rated_parity(engine_conn):
    conn, engine = engine_conn
    role = "compressor_operating_status"
    point_key = "synth:ref:compressor-status-01"
    points = [{"site_id": SITE, "point_key": point_key, "equipment_id": RTU, "role": role}]
    samples = _samples(SITE, point_key, [0, 1, 1, 1, 0])
    design = [(SITE, RTU, "rated_cooling_capacity", 55.0, None, "rdf_declared", "KiloW")]
    load_pilot_core(conn, engine, points=points, samples=samples, design_params=design)
    sql_rows = execute_sql(
        conn,
        engine,
        render_mech_cooling_pct_rated(engine, site_id=SITE, proof_role=role),
    )
    idx = pd.to_datetime([T0 + i * STEP for i in range(5)], unit="ms", utc=True)
    pd_row = mech_cooling_pct_rated_pandas(pd.Series([0, 1, 1, 1, 0], index=idx), rated_kw=55.0, max_gap_ms=GAP_MS)
    s = sql_rows[0]
    assert s["equipment_id"] == RTU
    assert math.isclose(s["cooling_on_h"], pd_row["cooling_on_h"], rel_tol=0, abs_tol=1e-9)
    assert math.isclose(s["cooling_on_h_per_kw_rated"], pd_row["cooling_on_h_per_kw_rated"], rel_tol=0, abs_tol=1e-9)


def test_meter_equipment_rollup_parity(engine_conn):
    conn, engine = engine_conn
    point_key = "synth:ref:electric-energy-01"
    points = [
        {"site_id": SITE, "point_key": point_key, "equipment_id": METER, "role": "electric_energy"},
    ]
    samples = _samples(SITE, point_key, [10.0, 12.0, 15.5])
    topology = [(SITE, METER, CHILLER, "meters", "electric", "brick_feeds")]
    load_pilot_core(
        conn,
        engine,
        points=points,
        samples=samples,
        topology_rows=topology,
    )
    sql_rows = execute_sql(
        conn,
        engine,
        render_meter_equipment_rollup_daily(engine, site_id=SITE, limit=10),
    )
    daily = pd.DataFrame(
        [
            {"equipment_id": METER, "day_ms": T0 - (T0 % 86_400_000), "delta_val": 5.5},
        ]
    )
    pd_out = meter_equipment_rollup_pandas(daily, [(METER, CHILLER)])
    assert len(sql_rows) >= 1
    assert sql_rows[0]["equipment_id"] == CHILLER
    assert math.isclose(float(sql_rows[0]["served_energy_delta"]), float(pd_out.iloc[0]["served_energy_delta"]))
