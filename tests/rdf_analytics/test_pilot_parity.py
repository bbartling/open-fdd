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
    economizer_fan_on_h_pandas,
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

# History bridge uses short equipment_id; RDF tables use distinct focus IRIs (#2118).
EQ_ID = "E1"
EQ_URI = "http://data.ashrae.org/standard223#Instance/synth-ahu-alpha"
RTU_ID = "R1"
RTU_URI = "http://data.ashrae.org/standard223#Instance/synth-rtu-alpha"
METER_ID = "M1"
METER_URI = "http://data.ashrae.org/standard223#Instance/synth-meter-alpha"
CHILLER_ID = "C1"
CHILLER_URI = "http://data.ashrae.org/standard223#Instance/synth-chiller-alpha"
S223_AHU = "http://data.ashrae.org/standard223#AirHandlingUnit"
S223_RTU = "http://data.ashrae.org/standard223#RooftopUnit"

GAP_MS = 300_000
T0 = 1_700_000_000_000
STEP = 300_000


def _samples(site: str, point_key: str, values: list[float]) -> list[tuple]:
    return [(site, point_key, T0 + i * STEP, v) for i, v in enumerate(values)]


def _equip(site: str, uri: str, eq_id: str, s223_class: str) -> tuple:
    return (site, uri, eq_id, s223_class, eq_id)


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


def test_gate0_validation_status_pk_matches_shared_contract():
    from open_fdd.rdf_bindings.ingest import load_gate0_schema

    schema = load_gate0_schema()
    assert schema["tables"]["fdd.rdf_validation_status"]["primary_key"] == [
        "site_id",
        "equipment_uri",
        "computation_id",
        "subject_id",
    ]


def test_economizer_design_context_parity(engine_conn):
    conn, engine = engine_conn
    roles = [(EQ_ID, "fan", "synth:ref:supply-fan-status-01")]
    points = insert_points_from_roles(SITE, roles)
    samples = _samples(SITE, "synth:ref:supply-fan-status-01", [0, 1, 1, 0, 1])
    design = [
        (SITE, EQ_URI, "design_supply_airflow", 12.5, None, "rdf_declared", "L-PER-SEC"),
        (SITE, EQ_URI, "min_oa_fraction", 0.2, None, "rdf_declared", "NUM"),
        (SITE, EQ_URI, "economizer_type", None, "dry_bulb_only", "rdf_declared", "TEXT"),
    ]
    validation = [(SITE, EQ_URI, "economizer_metrics", True, "ELIGIBLE", None)]
    load_pilot_core(
        conn,
        engine,
        points=points,
        samples=samples,
        equipment_rows=[_equip(SITE, EQ_URI, EQ_ID, S223_AHU)],
        design_params=design,
        validation_rows=validation,
    )
    sql = render_economizer_design_context(engine, roles, site_id=SITE)
    sql_rows = execute_sql(conn, engine, sql)
    idx = pd.to_datetime([T0 + i * STEP for i in range(5)], unit="ms", utc=True)
    frame = pd.DataFrame({"fan": [0, 1, 1, 0, 1]}, index=idx)
    pd_rows = economizer_design_context_pandas(
        {EQ_ID: frame},
        roles,
        {EQ_ID: {"design_supply_airflow": 12.5, "min_oa_fraction": 0.2, "economizer_type": "dry_bulb_only"}},
        {EQ_ID: {"assessment_status": "ELIGIBLE", "reason_code": None}},
        max_gap_ms=GAP_MS,
    )
    assert len(sql_rows) == len(pd_rows) == 1
    s, p = sql_rows[0], pd_rows[0]
    assert s["equipment_id"] == p["equipment_id"] == EQ_ID
    assert math.isclose(s["fan_on_h"], p["fan_on_h"], rel_tol=0, abs_tol=1e-9)
    expected_fan_on_h = 2 * STEP / 3_600_000.0
    assert math.isclose(float(s["fan_on_h"]), expected_fan_on_h, rel_tol=0, abs_tol=1e-9)
    assert s["design_supply_airflow_lps"] == 12.5
    assert s["assessment_status"] == "ELIGIBLE"


def test_economizer_fan_hours_ignore_async_context_samples(engine_conn):
    conn, engine = engine_conn
    fan_key = "synth:ref:supply-fan-status-01"
    oat_key = "synth:ref:oat-01"
    roles = [(EQ_ID, "fan", fan_key), (EQ_ID, "oat", oat_key)]
    fan_ts = [T0, T0 + STEP, T0 + 2 * STEP]
    fan_vals = [1.0, 1.0, 0.0]
    fan_samples = [(SITE, fan_key, t, v) for t, v in zip(fan_ts, fan_vals)]
    oat_samples = [(SITE, oat_key, T0 + 150_000, 18.0)]
    load_pilot_core(
        conn,
        engine,
        points=insert_points_from_roles(SITE, roles),
        samples=fan_samples + oat_samples,
        equipment_rows=[_equip(SITE, EQ_URI, EQ_ID, S223_AHU)],
        validation_rows=[(SITE, EQ_URI, "economizer_metrics", True, "ELIGIBLE", None)],
    )
    sql_rows = execute_sql(
        conn, engine, render_economizer_design_context(engine, roles, site_id=SITE, max_gap_seconds=300)
    )
    idx = pd.to_datetime(fan_ts, unit="ms", utc=True)
    union_idx = pd.to_datetime([T0, T0 + 150_000, T0 + STEP, T0 + 2 * STEP], unit="ms", utc=True)
    wide = pd.DataFrame(
        {"fan": [1.0, None, 1.0, 0.0], "oat": [None, 18.0, None, None]},
        index=union_idx,
    )
    pd_rows = economizer_design_context_pandas(
        {EQ_ID: wide},
        roles,
        {EQ_ID: {}},
        {EQ_ID: {"assessment_status": "ELIGIBLE", "reason_code": None}},
        max_gap_ms=GAP_MS,
    )
    assert len(sql_rows) == 1
    assert len(pd_rows) == 1
    assert math.isclose(float(sql_rows[0]["fan_on_h"]), float(pd_rows[0]["fan_on_h"]), rel_tol=0, abs_tol=1e-9)
    assert math.isclose(float(sql_rows[0]["fan_on_h"]), 2 * STEP / 3_600_000.0, rel_tol=0, abs_tol=1e-9)


def test_economizer_fan_hours_gap_over_limit(engine_conn):
    conn, engine = engine_conn
    fan_key = "synth:ref:supply-fan-status-01"
    roles = [(EQ_ID, "fan", fan_key)]
    gap_ms = 600_000
    fan_ts = [T0, T0 + gap_ms, T0 + gap_ms + STEP]
    fan_vals = [1.0, 1.0, 0.0]
    load_pilot_core(
        conn,
        engine,
        points=insert_points_from_roles(SITE, roles),
        samples=[(SITE, fan_key, t, v) for t, v in zip(fan_ts, fan_vals)],
        equipment_rows=[_equip(SITE, EQ_URI, EQ_ID, S223_AHU)],
        validation_rows=[(SITE, EQ_URI, "economizer_metrics", True, "ELIGIBLE", None)],
    )
    sql_rows = execute_sql(
        conn,
        engine,
        render_economizer_design_context(engine, roles, site_id=SITE, max_gap_seconds=300),
    )
    idx = pd.to_datetime(fan_ts, unit="ms", utc=True)
    pd_h = economizer_design_context_pandas(
        {EQ_ID: pd.DataFrame({"fan": fan_vals}, index=idx)},
        roles,
        {EQ_ID: {}},
        {EQ_ID: {"assessment_status": "ELIGIBLE", "reason_code": None}},
        max_gap_ms=GAP_MS,
    )[0]["fan_on_h"]
    assert math.isclose(float(sql_rows[0]["fan_on_h"]), pd_h, rel_tol=0, abs_tol=1e-9)
    assert float(sql_rows[0]["fan_on_h"]) == pytest.approx(STEP / 3_600_000.0)


def test_economizer_not_assessed_reason_preserved(engine_conn):
    conn, engine = engine_conn
    roles = [(EQ_ID, "fan", "synth:ref:supply-fan-status-01")]
    load_pilot_core(
        conn,
        engine,
        points=insert_points_from_roles(SITE, roles),
        samples=_samples(SITE, "synth:ref:supply-fan-status-01", [1, 1]),
        equipment_rows=[_equip(SITE, EQ_URI, EQ_ID, S223_AHU)],
        validation_rows=[
            (SITE, EQ_URI, "economizer_metrics", False, "NOT_ASSESSED", "MISSING_REQUIRED_ROLE"),
        ],
    )
    row = execute_sql(conn, engine, render_economizer_design_context(engine, roles, site_id=SITE))[0]
    assert row["assessment_status"] == "NOT_ASSESSED"
    assert row["reason_code"] == "MISSING_REQUIRED_ROLE"


def test_motor_run_hours_per_rated_kw_distinct_id_uri(engine_conn):
    conn, engine = engine_conn
    role = "supply_fan_operating_status"
    point_key = "synth:ref:supply-fan-status-01"
    points = [{"site_id": SITE, "point_key": point_key, "equipment_id": EQ_ID, "role": role}]
    samples = _samples(SITE, point_key, [0, 1, 1, 0])
    design = [(SITE, EQ_URI, "motor_rated_power", 7.5, None, "rdf_declared", "KiloW")]
    load_pilot_core(
        conn,
        engine,
        points=points,
        samples=samples,
        equipment_rows=[_equip(SITE, EQ_URI, EQ_ID, S223_AHU)],
        design_params=design,
    )
    sql_rows = execute_sql(
        conn,
        engine,
        render_motor_run_hours_per_rated_kw(engine, site_id=SITE, motor_role=role),
    )
    idx = pd.to_datetime([T0 + i * STEP for i in range(4)], unit="ms", utc=True)
    pd_row = run_hours_per_rated_kw_pandas(pd.Series([0, 1, 1, 0], index=idx), rated_kw=7.5, max_gap_ms=GAP_MS)
    assert EQ_ID != EQ_URI
    s = sql_rows[0]
    assert s["equipment_id"] == EQ_ID
    assert math.isclose(s["run_hours"], pd_row["run_hours"], rel_tol=0, abs_tol=1e-9)
    assert s["motor_rated_power_kw"] == 7.5
    assert math.isclose(s["run_hours_per_kw"], pd_row["run_hours_per_kw"], rel_tol=0, abs_tol=1e-9)


def test_mech_cooling_pct_rated_parity(engine_conn):
    conn, engine = engine_conn
    role = "compressor_operating_status"
    point_key = "synth:ref:compressor-status-01"
    points = [{"site_id": SITE, "point_key": point_key, "equipment_id": RTU_ID, "role": role}]
    samples = _samples(SITE, point_key, [0, 1, 1, 1, 0])
    design = [(SITE, RTU_URI, "rated_cooling_capacity", 55.0, None, "rdf_declared", "KiloW")]
    load_pilot_core(
        conn,
        engine,
        points=points,
        samples=samples,
        equipment_rows=[_equip(SITE, RTU_URI, RTU_ID, S223_RTU)],
        design_params=design,
    )
    sql_rows = execute_sql(
        conn,
        engine,
        render_mech_cooling_pct_rated(engine, site_id=SITE, proof_role=role),
    )
    idx = pd.to_datetime([T0 + i * STEP for i in range(5)], unit="ms", utc=True)
    pd_row = mech_cooling_pct_rated_pandas(pd.Series([0, 1, 1, 1, 0], index=idx), rated_kw=55.0, max_gap_ms=GAP_MS)
    s = sql_rows[0]
    assert s["equipment_id"] == RTU_ID
    assert math.isclose(s["cooling_on_h"], pd_row["cooling_on_h"], rel_tol=0, abs_tol=1e-9)
    assert math.isclose(s["cooling_on_h_per_kw_rated"], pd_row["cooling_on_h_per_kw_rated"], rel_tol=0, abs_tol=1e-9)


def test_meter_equipment_rollup_parity(engine_conn):
    conn, engine = engine_conn
    energy_key = "synth:ref:electric-energy-01"
    power_key = "synth:ref:electric-power-01"
    points = [
        {"site_id": SITE, "point_key": energy_key, "equipment_id": METER_ID, "role": "electric_energy"},
        {"site_id": SITE, "point_key": power_key, "equipment_id": METER_ID, "role": "electric_power"},
    ]
    energy_samples = _samples(SITE, energy_key, [10.0, 12.0, 15.5])
    power_samples = _samples(SITE, power_key, [10.0, 110.0, 10.0])
    topology = [(SITE, METER_URI, CHILLER_URI, "meters", "electric", "brick_feeds")]
    load_pilot_core(
        conn,
        engine,
        points=points,
        samples=energy_samples + power_samples,
        equipment_rows=[
            _equip(SITE, METER_URI, METER_ID, S223_AHU),
            _equip(SITE, CHILLER_URI, CHILLER_ID, S223_AHU),
        ],
        topology_rows=topology,
    )
    sql_rows = execute_sql(
        conn,
        engine,
        render_meter_equipment_rollup_daily(engine, site_id=SITE, limit=10),
    )
    day_ms = T0 - (T0 % 86_400_000)
    daily = pd.DataFrame(
        [
            {
                "equipment_id": METER_ID,
                "role": "electric_energy",
                "day_ms": day_ms,
                "delta_val": 5.5,
            }
        ]
    )
    pd_out = meter_equipment_rollup_pandas(daily, [(METER_ID, CHILLER_ID)])
    assert METER_ID != METER_URI and CHILLER_ID != CHILLER_URI
    assert len(sql_rows) >= 1
    assert sql_rows[0]["equipment_id"] == CHILLER_ID
    assert math.isclose(float(sql_rows[0]["served_energy_delta"]), 5.5, rel_tol=0, abs_tol=1e-9)
    assert math.isclose(float(sql_rows[0]["served_energy_delta"]), float(pd_out.iloc[0]["served_energy_delta"]))


def test_same_equipment_id_two_sites_isolated():
    other_site = "urn:open-fdd.org:conformance:site/synth-beta"
    other_uri = "http://data.ashrae.org/standard223#Instance/synth-ahu-beta"
    conn = duckdb.connect(":memory:")
    try:
        role = "supply_fan_operating_status"
        point_key = "synth:ref:supply-fan-status-01"
        load_pilot_core(
            conn,
            "duckdb",
            points=[{"site_id": SITE, "point_key": point_key, "equipment_id": EQ_ID, "role": role}],
            samples=_samples(SITE, point_key, [0, 1, 1]),
            equipment_rows=[
                _equip(SITE, EQ_URI, EQ_ID, S223_AHU),
                _equip(other_site, other_uri, EQ_ID, S223_AHU),
            ],
            design_params=[
                (SITE, EQ_URI, "motor_rated_power", 10.0, None, "rdf_declared", "KiloW"),
                (other_site, other_uri, "motor_rated_power", 99.0, None, "rdf_declared", "KiloW"),
            ],
        )
        row = execute_sql(
            conn,
            "duckdb",
            render_motor_run_hours_per_rated_kw("duckdb", site_id=SITE, motor_role=role),
        )[0]
        assert row["motor_rated_power_kw"] == 10.0
    finally:
        conn.close()
