"""Weekly run hours for every motor family (#1649): the families, the SQL, and the pandas twin on one core model.

``sql/analytics/motor_roles.json`` is the one family list. The SQL (SQLite and DuckDB in-process, PostgreSQL when POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1 are set) and
``open_fdd.analytics.motor_runtime.weekly_motor_hours`` must return the same rows on the same points and samples.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest

from open_fdd.analytics.motor_runtime import load_motor_roles, motor_sql_parts, role_family, weekly_motor_hours
from open_fdd.analytics.sql_anomaly import create_core, load_core
from open_fdd.analytics.sql_runtime import _connect, render_runtime_sql, render_skipped_sql, run_runtime_sql, run_skipped_sql

ROOT = Path(__file__).resolve().parents[1]
H = 3_600_000
WEEK = 7 * 24 * H
T0 = 1_772_409_600_000  # 2026-03-02 00:00 UTC, a Monday
ENGINES = ["sqlite", "duckdb"]


def _roles_by_name() -> dict:
    return {r["role"]: r for r in json.loads((ROOT / "roles/openfdd-roles.json").read_text(encoding="utf-8"))["roles"]}


def test_every_motor_role_is_an_on_off_223p_role():
    contract = _roles_by_name()
    roles = role_family()
    for role, (_family, pref) in roles.items():
        assert role in contract, f"{role} is not in roles/openfdd-roles.json"
        r = contract[role]
        assert r["value_type"] == "boolean", role
        cls = r["s223"]["property_class"]
        assert cls == ("s223:EnumeratedObservableProperty" if pref == 1 else "s223:EnumeratedActuatableProperty"), role
        assert role.endswith("_operating_status" if pref == 1 else "_command"), role
        assert "mode" not in role and "position" not in role and "speed" not in role, role
    assert "operating_status" not in roles  # the derived generic role is not a motor


def test_the_contract_has_no_motor_role_the_families_miss():
    """Every boolean on/off operating-status or command role of a fan, pump, compressor, chiller or boiler is listed."""
    kinds = ("fan", "pump", "compressor", "chiller", "boiler")
    found = {n for n, r in _roles_by_name().items()
             if r["value_type"] == "boolean" and n.endswith(("_operating_status", "_command"))
             and any(k in n for k in kinds) and not any(x in n for x in ("mode", "position", "speed"))}
    assert found == set(role_family())


def test_run_proof_roles_are_motor_roles():
    proof = json.loads((ROOT / "sql/fdd/run_proof.json").read_text(encoding="utf-8"))["own"]
    assert set(proof["status"]) | set(proof["command"]) <= set(role_family())


def test_packaged_copies_are_the_repo_files():
    for name in ("motor_roles.json", "motor_weekly_runtime.sql", "motor_weekly_runtime_skipped.sql"):
        repo = (ROOT / "sql/analytics" / name).read_bytes().replace(b"\r\n", b"\n")
        packed = (ROOT / "open_fdd/data" / name).read_bytes().replace(b"\r\n", b"\n")
        assert packed == repo, name
    assert load_motor_roles()["max_weeks"] == 52


def test_render_takes_the_roles_from_the_definition_and_caps_weeks():
    parts = motor_sql_parts()
    for engine in ENGINES:
        sql = render_runtime_sql(engine)
        assert parts["motor_roles"] in sql and parts["family_case"] in sql
        assert "'pump_cmd'" not in sql and "'condenser_water_pump_command'" in sql and "'boiler_operating_status'" in sql
        assert "{" not in sql and "{" not in render_skipped_sql(engine)
    assert "week_start_ms > last_week_ms - 31147200000" in render_runtime_sql("sqlite")  # 51.5 weeks
    assert "week_start_ms > last_week_ms - 907200000" in render_runtime_sql("sqlite", max_weeks=2)  # 1.5 weeks
    for bad in (0, 53):
        with pytest.raises(ValueError):
            render_runtime_sql("sqlite", max_weeks=bad)


def _pt(key, eq, role):
    return {"site_id": "local", "point_key": key, "equipment_id": eq, "role": role}


def _s(key, n, step, value, start=T0):
    return [("local", key, start + i * step, float(value(i) if callable(value) else value)) for i in range(n)]


def _model():
    """One equipment per case: status+command (status wins), command only, an ambiguous family, never-motor roles."""
    points = [
        _pt("a_s", "AHU-1", "supply_fan_operating_status"), _pt("a_c", "AHU-1", "supply_fan_command"),
        _pt("a_r", "AHU-1", "return_fan_command"),
        _pt("t_c", "TWR-1", "cooling_tower_fan_command"), _pt("cw_c", "TWR-1", "condenser_water_pump_command"),
        _pt("ch_s", "CH-1", "chiller_operating_status"), _pt("ch_c", "CH-1", "chiller_command"),
        _pt("co_s", "RTU-1", "compressor_operating_status"), _pt("b_s", "BLR-1", "boiler_operating_status"),
        _pt("p_x", "P-1", "pump_operating_status"), _pt("p_y", "P-1", "pump_operating_status"),
        _pt("p_c", "P-2", "chilled_water_pump_command"),
        _pt("d_1", "AHU-1", "damper_position_command"), _pt("v_1", "AHU-1", "supply_fan_speed_command"),
        _pt("o_1", "AHU-1", "operating_status"),
    ]
    n = 3 * 24 * 12  # three days at 5 minutes
    five = 300_000
    samples = []
    samples += _s("a_s", n, five, lambda i: 1 if (i // 12) % 24 < 12 else 0)       # 12 h a day
    samples += _s("a_c", n, five, 1)                                                # loses to the status
    samples += _s("a_r", n, five, 1)                                                # command only
    samples += _s("t_c", n, five, lambda i: 50 if i % 2 else 0)                     # a percent: on when above 5 %
    samples += _s("cw_c", n, five, 1)
    samples += _s("ch_s", n, five, lambda i: 1 if i < n // 2 else 0)
    samples += _s("ch_c", n, five, 0)
    samples += _s("co_s", n, five, 1)
    samples += _s("b_s", 8, 3 * H, 1)                                               # 3 h steps: a gap over 1 h is unknown
    samples += _s("p_x", n, five, 1) + _s("p_y", n, five, 1)                        # ambiguous
    samples += _s("p_c", n, five, 1)
    for key in ("d_1", "v_1", "o_1"):
        samples += _s(key, n, five, 1)                                              # never a motor
    return points, samples


def _sql(engine, points, samples, **kw):
    conn = _connect(engine)
    try:
        create_core(conn, engine)
        load_core(conn, engine, points, samples)
        skip_kw = {k: v for k, v in kw.items() if k in ("site_id", "equipment_ids", "start_ms", "end_ms")}
        return run_runtime_sql(conn, engine, **kw), run_skipped_sql(conn, engine, **skip_kw)
    finally:
        conn.close()


def _cmp(got, want):
    keys = ("equipment_id", "signal", "motor_family", "week_start_ms", "n_samples", "partial_week")
    assert [{k: r[k] for k in keys} for r in got] == [{k: r[k] for k in keys} for r in want]
    for a, b in zip(got, want):
        assert a["run_hours"] == pytest.approx(b["run_hours"], abs=1e-9)


@pytest.mark.parametrize("engine", ENGINES)
def test_sql_matches_the_pandas_twin(engine):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    points, samples = _model()
    rows, skipped = _sql(engine, points, samples)
    want, want_skipped = weekly_motor_hours(points, samples)
    _cmp(rows, want)
    assert skipped == want_skipped == [{"equipment_id": "P-1", "family": "pump", "n_points": 2, "reason": "ambiguous_binding"}]
    by = {(r["equipment_id"], r["motor_family"]): r for r in rows}
    assert by[("AHU-1", "supply_fan")]["signal"] == "supply_fan_operating_status"   # status wins over the command
    assert by[("AHU-1", "supply_fan")]["run_hours"] == pytest.approx(36.0)
    assert by[("AHU-1", "return_fan")]["signal"] == "return_fan_command"             # command only
    assert ("P-1", "pump") not in by                                                 # ambiguous: skipped, not summed
    assert by[("TWR-1", "cooling_tower_fan")]["run_hours"] == pytest.approx(36.0, rel=0.01)  # on every other sample
    assert by[("CH-1", "chiller")]["signal"] == "chiller_operating_status"           # the command is all 0
    assert ("BLR-1", "boiler") not in by                                             # 3 h steps are unknown time
    assert {r["equipment_id"] for r in rows} == {"AHU-1", "TWR-1", "CH-1", "RTU-1", "P-2"}
    assert not any("damper" in r["signal"] or "speed" in r["signal"] or r["signal"] == "operating_status" for r in rows)
    assert all(r["partial_week"] for r in rows)                                       # three days only


@pytest.mark.parametrize("engine", ENGINES)
def test_more_than_52_weeks_are_capped_to_the_latest(engine):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    points = [_pt("f", "AHU-1", "supply_fan_command")]
    samples = _s("f", 60 * 7 * 24 + 1, H, 1)                                          # 60 weeks of hourly samples, always on
    rows, _ = _sql(engine, points, samples)
    want, _ = weekly_motor_hours(points, samples)
    _cmp(rows, want)
    assert len(rows) == 52
    assert rows[0]["week_start_ms"] == T0 + 8 * WEEK and rows[-1]["week_start_ms"] == T0 + 59 * WEEK
    assert all(r["run_hours"] == pytest.approx(168.0) for r in rows)
    short, _ = _sql(engine, points, samples, max_weeks=4)
    assert [r["week_start_ms"] for r in short] == [T0 + w * WEEK for w in range(56, 60)]
    assert [r["week_start_ms"] for r in weekly_motor_hours(points, samples, max_weeks_kept=4)[0]] == [r["week_start_ms"] for r in short]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_partial_week_and_omitted_idle_weeks(engine):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    points = [_pt("f", "AHU-1", "supply_fan_operating_status")]
    # week 0: on for 2 days, then the series stops; week 1: always off (no row); week 2: on all week
    samples = (_s("f", 49, H, 1) + _s("f", 7 * 24, H, 0, start=T0 + WEEK)
               + _s("f", 7 * 24 + 1, H, 1, start=T0 + 2 * WEEK))
    rows, _ = _sql(engine, points, samples)
    want, _ = weekly_motor_hours(points, samples)
    _cmp(rows, want)
    by = {r["week_start_ms"]: r for r in rows}
    assert T0 + WEEK not in by                                                       # no ON time: omitted
    assert by[T0 + 2 * WEEK]["run_hours"] == pytest.approx(168.0) and by[T0 + 2 * WEEK]["partial_week"] is False
    assert by[T0]["run_hours"] == pytest.approx(48.0) and by[T0]["partial_week"] is True


@pytest.mark.skipif(not (os.environ.get("POSTGRES_TEST_URL") and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"),
                    reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
def test_postgres_matches_the_pandas_twin():
    psycopg = pytest.importorskip("psycopg")
    points, samples = _model()
    want, want_skipped = weekly_motor_hours(points, samples)
    base = os.environ["POSTGRES_TEST_URL"]
    dbname = f"openfdd_motorfam_{secrets.token_hex(6)}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        url = urlunparse(urlparse(base)._replace(path=f"/{dbname}"))
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("SET TIME ZONE 'UTC'")
            create_core(conn, "postgres")
            load_core(conn, "postgres", points, samples)
            rows, skipped = run_runtime_sql(conn, "postgres"), run_skipped_sql(conn, "postgres")
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
    _cmp(rows, want)
    assert skipped == want_skipped and len(rows) > 0
