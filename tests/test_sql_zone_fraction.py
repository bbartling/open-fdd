"""Zone satisfied fraction: sql/analytics/zone_satisfied_fraction.sql == zone_satisfied_fraction_pandas.

SQLite and DuckDB run in-process; standalone PostgreSQL runs when POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1 are set.
"""
from __future__ import annotations

import math
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest

pd = pytest.importorskip("pandas")
import numpy as np  # noqa: E402

from open_fdd.analytics.sql_zone_fraction import (  # noqa: E402
    load_zone_relations,
    min_valid_zones,
    render_zone_fraction_sql,
    run_zone_fraction_sql,
    zone_fraction_sql_template,
    zone_satisfied_fraction_pandas,
    zone_satisfied_fraction_sql,
)

ROOT = Path(__file__).resolve().parents[1]
LO, HI = 20.5555556, 23.888888889
MIN = 60_000
T0 = 1_767_225_600_000   # 2026-01-01T00:00:00Z

ENGINES = ["sqlite", "duckdb"]


def _same(a: pd.DataFrame, b: pd.DataFrame) -> None:
    assert a["t_ms"].tolist() == b["t_ms"].tolist()
    assert a["n_valid"].tolist() == b["n_valid"].tolist()
    assert a["n_satisfied"].tolist() == b["n_satisfied"].tolist()
    for x, y in zip(a["zone_satisfied_fraction"], b["zone_satisfied_fraction"]):
        if x is None or y is None:
            assert x is None and y is None
        else:
            assert math.isclose(float(x), float(y), abs_tol=1e-12)


def _both(samples, grid, engine, lo=LO, hi=HI, gap=3600.0, n_zones=None, share=0.5):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    want = zone_satisfied_fraction_pandas(samples, grid, lo, hi, gap, n_zones, share)
    got = zone_satisfied_fraction_sql(samples, grid, lo, hi, gap, engine=engine, n_zones=n_zones, min_valid_share=share)
    _same(got, want)
    return got


def test_packaged_sql_is_the_repo_file():
    repo = (ROOT / "sql" / "analytics" / "zone_satisfied_fraction.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert zone_fraction_sql_template().replace("\r\n", "\n") == repo


def test_render_checks_inputs():
    sql = render_zone_fraction_sql(20.0, 24.0, 1800.0)
    assert "{" not in sql and "--" not in sql and "<= 1800000" in sql
    for bad in ({"lo": float("nan"), "hi": 24.0}, {"lo": 25.0, "hi": 24.0}, {"lo": 20.0, "hi": 24.0, "max_gap_seconds": 0}):
        with pytest.raises(ValueError):
            render_zone_fraction_sql(**bad)


def test_min_valid_zones_is_ceil_with_a_float_guard():
    assert [min_valid_zones(n, 0.5) for n in (None, 0, 1, 2, 3, 10, 20)] == [1, 1, 1, 1, 2, 5, 10]
    assert min_valid_zones(10, 0.3) == 3          # 0.3 * 10 = 3.0000000000000004: not 4
    assert min_valid_zones(10, 0.7) == 7 and min_valid_zones(7, 0.1) == 1
    assert min_valid_zones(10, 0.0) == 1 and min_valid_zones(10, 1.0) == 10
    for bad in ((10, -0.1), (10, 1.1), (10, float("nan")), (-1, 0.5)):
        with pytest.raises(ValueError):
            min_valid_zones(*bad)
    sql = render_zone_fraction_sql(LO, HI, 3600.0, 20, 0.5)
    assert "{" not in sql and "COUNT(v.zone_key) < 10 THEN NULL" in sql


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("n_reporting,expect", [(4, None), (5, 0.8), (6, 0.8333333333333334)])
def test_min_valid_boundary_at_exactly_ceil(engine, n_reporting, expect):
    """10 zones served, share 0.5: 5 valid decide, 4 do not. Zone 0 is outside the band, the rest inside."""
    samples = [(f"z{i}", T0, 30.0 if i == 0 else 22.0) for i in range(n_reporting)]
    got = _both(samples, [T0], engine, n_zones=10, share=0.5)
    assert got["n_valid"].tolist() == [n_reporting]
    assert got["zone_satisfied_fraction"].tolist() == [None if expect is None else pytest.approx(expect)]


@pytest.mark.parametrize("engine", ENGINES)
def test_one_of_twenty_zones_is_unknown_not_zero_or_one(engine):
    got = _both([("z0", T0, 22.0)], [T0], engine, n_zones=20, share=0.5)
    assert got["n_valid"].tolist() == [1] and got["zone_satisfied_fraction"].tolist() == [None]
    old = _both([("z0", T0, 22.0)], [T0], engine, n_zones=20, share=0.0)   # share 0: the old behaviour, any valid zone
    assert old["zone_satisfied_fraction"].tolist() == [1.0]


@pytest.mark.parametrize("engine", ENGINES)
def test_share_one_needs_every_served_zone(engine):
    three = [(f"z{i}", T0, 22.0) for i in range(3)]
    assert _both(three, [T0], engine, n_zones=3, share=1.0)["zone_satisfied_fraction"].tolist() == [1.0]
    assert _both(three[:2], [T0], engine, n_zones=3, share=1.0)["zone_satisfied_fraction"].tolist() == [None]


@pytest.mark.parametrize("engine", ENGINES)
def test_n_zones_not_matching_samples(engine):
    """n_zones counts the zones served, with or without samples; a zone count below the sample count never raises the bar."""
    two = [("z0", T0, 22.0), ("z1", T0, 30.0)]
    assert _both(two, [T0], engine, n_zones=1, share=1.0)["zone_satisfied_fraction"].tolist() == [0.5]   # more samples than zones: fine
    assert _both(two, [T0], engine, n_zones=None, share=1.0)["zone_satisfied_fraction"].tolist() == [0.5]   # unknown count: at least one
    assert _both(two, [T0], engine, n_zones=0, share=0.5)["zone_satisfied_fraction"].tolist() == [0.5]
    assert _both(two, [T0], engine, n_zones=8, share=0.5)["zone_satisfied_fraction"].tolist() == [None]   # 2 of 8 served: needs 4


@pytest.mark.parametrize("engine", ENGINES)
def test_min_valid_is_decided_per_time_step(engine):
    """Zones drop out and come back: a step is known only while enough zones are fresh."""
    samples = [(f"z{i}", T0, 22.0) for i in range(4)] + [(f"z{i}", T0 + 30 * MIN, 22.0) for i in range(2)]
    grid = [T0, T0 + 30 * MIN, T0 + 70 * MIN, T0 + 90 * MIN]
    got = _both(samples, grid, engine, n_zones=6, share=0.5)   # needs 3
    # +30 min: 2 fresh updates, 2 older still inside 1 h = 4 valid; +70 min: z2, z3 expired (age 70 min), z0, z1 fresh (40 min) = 2; +90 min: z0, z1 at exactly 60 min are still valid = 2
    assert got["n_valid"].tolist() == [4, 4, 2, 2]
    assert got["zone_satisfied_fraction"].tolist() == [1.0, 1.0, None, None]


@pytest.mark.parametrize("engine", ENGINES)
def test_band_edges_are_inclusive(engine):
    samples = [("z1", T0, LO), ("z2", T0, HI), ("z3", T0, LO - 1e-6), ("z4", T0, HI + 1e-6)]
    got = _both(samples, [T0], engine)
    assert got["n_valid"].tolist() == [4]
    assert got["n_satisfied"].tolist() == [2]
    assert got["zone_satisfied_fraction"].tolist() == [0.5]


@pytest.mark.parametrize("engine", ENGINES)
def test_sample_expires_after_the_max_gap(engine):
    samples = [("z1", T0, 22.0), ("z2", T0 + 30 * MIN, 30.0)]
    grid = [T0, T0 + 60 * MIN, T0 + 60 * MIN + 1, T0 + 90 * MIN, T0 + 90 * MIN + 1]
    got = _both(samples, grid, engine)
    # z1 is valid through exactly 1 h (age == MAX_GAP_HOURS is still valid), z2 from +30 min to +90 min
    assert got["n_valid"].tolist() == [1, 2, 1, 1, 0]
    assert got["zone_satisfied_fraction"].tolist() == [1.0, 0.5, 0.0, 0.0, None]


@pytest.mark.parametrize("engine", ENGINES)
def test_zero_zones_and_before_first_sample_are_unknown(engine):
    got = _both([], [T0, T0 + MIN], engine)
    assert got["zone_satisfied_fraction"].tolist() == [None, None] and got["n_valid"].tolist() == [0, 0]
    got = _both([("z1", T0 + 10 * MIN, 22.0)], [T0, T0 + 10 * MIN], engine)   # nothing at or before T0
    assert got["zone_satisfied_fraction"].tolist() == [None, 1.0]


@pytest.mark.parametrize("engine", ENGINES)
def test_one_zone_is_zero_or_one(engine):
    samples = [("z1", T0, 22.0), ("z1", T0 + 5 * MIN, 26.0), ("z1", T0 + 10 * MIN, 22.0)]
    got = _both(samples, [T0, T0 + 5 * MIN, T0 + 7 * MIN, T0 + 10 * MIN], engine)
    assert got["zone_satisfied_fraction"].tolist() == [1.0, 0.0, 0.0, 1.0]


@pytest.mark.parametrize("engine", ENGINES)
def test_unbound_zone_is_not_a_zone(engine):
    """A VAV with no zone temperature sends no rows: it is neither satisfied nor unsatisfied (the denominator is bound zones)."""
    only_one = _both([("bound", T0, 22.0)], [T0], engine)
    assert only_one["n_valid"].tolist() == [1] and only_one["zone_satisfied_fraction"].tolist() == [1.0]
    unbound_only = _both([("unbound", T0, float("nan")), ("unbound", T0, float("inf"))], [T0], engine)   # non-finite = no sample
    assert unbound_only["zone_satisfied_fraction"].tolist() == [None]


@pytest.mark.parametrize("engine", ENGINES)
def test_duplicate_instant_is_averaged(engine):
    got = _both([("z1", T0, 18.0), ("z1", T0, 26.0)], [T0], engine)   # mean 22 degC: inside
    assert got["zone_satisfied_fraction"].tolist() == [1.0] and got["n_valid"].tolist() == [1]


@pytest.mark.parametrize("engine", ENGINES)
def test_duplicate_grid_timestamps_do_not_double_count(engine):
    """A hand-fed zsf_grid with a repeated timestamp answers once for it: n_valid is not doubled."""
    import sqlite3

    if engine == "duckdb":
        duckdb = pytest.importorskip("duckdb")
        conn = duckdb.connect(":memory:")
    else:
        conn = sqlite3.connect(":memory:")
    try:
        samples = [("z1", T0, 22.0), ("z2", T0, 30.0)]
        load_zone_relations(conn, engine, samples, [T0, T0 + MIN])
        conn.execute(f"INSERT INTO zsf_grid VALUES ({T0})")   # the duplicate
        got = run_zone_fraction_sql(conn, engine, LO, HI)
    finally:
        conn.close()
    assert got["t_ms"].tolist() == [T0, T0 + MIN]
    assert got["n_valid"].tolist() == [2, 2] and got["n_satisfied"].tolist() == [1, 1]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_random_sites_agree(engine, seed):
    rng = np.random.default_rng(seed)
    grid = [T0 + i * 5 * MIN for i in range(288)]
    rows = []
    for z in range(12):
        for t in grid:
            if rng.random() < 0.8:   # 20% dropouts: some gaps outlive the max gap
                rows.append((f"zone-{z}", t, float(rng.normal(22.2, 2.0))))
    rows = [r for r in rows if not (r[0] == "zone-3" and T0 + 40 * 5 * MIN <= r[1] < T0 + 120 * 5 * MIN)]   # a long outage
    got = _both(rows, grid, engine)
    assert got["zone_satisfied_fraction"].notna().sum() > 200 and 0.0 < got["zone_satisfied_fraction"].dropna().mean() < 1.0


def test_run_on_an_existing_connection():
    duckdb = pytest.importorskip("duckdb")
    conn = duckdb.connect(":memory:")
    try:
        load_zone_relations(conn, "duckdb", [("z1", T0, 22.0)], [T0])
        out = run_zone_fraction_sql(conn, "duckdb", LO, HI)
    finally:
        conn.close()
    assert out["zone_satisfied_fraction"].tolist() == [1.0]


def _postgres_configured() -> bool:
    return bool(os.environ.get("POSTGRES_TEST_URL")) and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"


@pytest.mark.skipif(not _postgres_configured(), reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
def test_postgres_matches_pandas():
    psycopg = pytest.importorskip("psycopg")
    base = os.environ["POSTGRES_TEST_URL"]
    dbname = f"openfdd_zsf_{secrets.token_hex(6)}"
    rng = np.random.default_rng(5)
    grid = [T0 + i * 5 * MIN for i in range(100)]
    rows = [(f"z{z}", t, float(rng.normal(22.2, 2.0))) for z in range(6) for t in grid if rng.random() < 0.85]
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        url = urlunparse(urlparse(base)._replace(path=f"/{dbname}"))
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("CREATE TEMP TABLE zsf_sample (zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION)")
            conn.execute("CREATE TEMP TABLE zsf_grid (t_ms BIGINT)")
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO zsf_sample VALUES (%s, %s, %s)", rows)
                cur.executemany("INSERT INTO zsf_grid VALUES (%s)", [(t,) for t in grid])
            got = run_zone_fraction_sql(conn, "postgres", LO, HI)
        _same(got, zone_satisfied_fraction_pandas(rows, grid, LO, HI))
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
