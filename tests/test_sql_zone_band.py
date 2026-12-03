"""Zone percentile band: sql/analytics/zone_percentile_band.sql == zone_band_pandas (SQLite and DuckDB in-process)."""
from __future__ import annotations

import math
import os
import random
import secrets
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest

pd = pytest.importorskip("pandas")

from open_fdd.analytics.sql_zone_band import (  # noqa: E402
    ZONE_BAND_MIN_ZONES,
    render_zone_band_sql,
    zone_band_pandas,
    zone_band_sql,
    run_zone_band_sql,
    zone_band_sql_template,
)

ROOT = Path(__file__).resolve().parents[1]
MIN = 60_000
T0 = 1_767_225_600_000   # 2026-01-01T00:00:00Z
ENGINES = ["sqlite", "duckdb"]


def _same(a: pd.DataFrame, b: pd.DataFrame) -> None:
    assert a["t_ms"].tolist() == b["t_ms"].tolist()
    assert a["n"].tolist() == b["n"].tolist()
    for c in ("p10", "p50", "p90"):
        for x, y in zip(a[c], b[c]):
            if x is None or y is None:
                assert x is None and y is None
            else:
                assert math.isclose(float(x), float(y), abs_tol=1e-9)


def _both(samples, engine, bucket=300.0, min_zones=ZONE_BAND_MIN_ZONES):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    want = zone_band_pandas(samples, bucket, min_zones)
    got = zone_band_sql(samples, bucket, min_zones, engine=engine)
    _same(got, want)
    return got


def test_packaged_sql_is_the_repo_file():
    repo = (ROOT / "sql" / "analytics" / "zone_percentile_band.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert zone_band_sql_template().replace("\r\n", "\n") == repo


def test_render_checks_inputs():
    sql = render_zone_band_sql(300.0, 5)
    assert "{" not in sql and "--" not in sql and "% 300000" in sql
    for bad in ({"bucket_seconds": 0}, {"bucket_seconds": float("nan")}, {"bucket_seconds": 60, "min_zones": 0}):
        with pytest.raises(ValueError):
            render_zone_band_sql(**bad)


@pytest.mark.parametrize("engine", ENGINES)
def test_type7_percentiles_of_five_zones(engine):
    samples = [(f"z{i}", T0, v) for i, v in enumerate([20.0, 21.0, 22.0, 23.0, 30.0])]
    got = _both(samples, engine)
    assert got["n"].tolist() == [5]
    # h = (n - 1) p: p10 -> 0.4 (20.4), p50 -> 2 (22), p90 -> 3.6 (23 + 0.6 * 7 = 27.2)
    assert [round(got[c][0], 9) for c in ("p10", "p50", "p90")] == [20.4, 22.0, 27.2]


@pytest.mark.parametrize("engine", ENGINES)
def test_fewer_than_five_zones_has_no_band(engine):
    samples = [(f"z{i}", T0, 20.0 + i) for i in range(4)] + [(f"z{i}", T0 + 5 * MIN, 20.0 + i) for i in range(5)]
    got = _both(samples, engine)
    assert got["n"].tolist() == [4, 5]
    assert got["p10"][0] is None and got["p50"][0] is None and got["p90"][0] is None
    assert got["p50"][1] == 22.0


@pytest.mark.parametrize("engine", ENGINES)
def test_a_zone_counts_once_per_bucket_and_nonfinite_is_no_sample(engine):
    samples = [("z0", T0, 10.0), ("z0", T0 + MIN, 20.0)] + [(f"z{i}", T0, 20.0) for i in range(1, 5)]
    samples += [("bad", T0, float("nan")), ("bad", T0, float("inf"))]
    got = _both(samples, engine)
    assert got["n"].tolist() == [5]   # z0 averaged (15), the non-finite zone is absent
    assert got["p10"][0] == pytest.approx(17.0) and got["p50"][0] == 20.0


@pytest.mark.parametrize("engine", ENGINES)
def test_empty(engine):
    assert len(_both([], engine)) == 0


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_random_sites_agree(engine, seed):
    rng = random.Random(seed)
    zones = rng.randint(1, 12)
    samples = [(f"z{z}", T0 + rng.randint(0, 40) * MIN, round(rng.uniform(15, 30), 3))
               for z in range(zones) for _ in range(rng.randint(0, 30))]
    _both(samples, engine, bucket=rng.choice([60.0, 300.0, 900.0]), min_zones=rng.choice([1, 3, 5]))


@pytest.mark.skipif(not (os.environ.get("POSTGRES_TEST_URL") and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"),
                    reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
def test_postgres_matches_pandas():
    psycopg = pytest.importorskip("psycopg")
    base = os.environ["POSTGRES_TEST_URL"]
    dbname = f"openfdd_zband_{secrets.token_hex(6)}"
    rng = random.Random(7)
    samples = [(f"z{z}", T0 + rng.randint(0, 40) * MIN, round(rng.uniform(15, 30), 3)) for z in range(9) for _ in range(25)]
    want = zone_band_pandas(samples, 300.0, 5)
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        url = urlunparse(urlparse(base)._replace(path=f"/{dbname}"))
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("CREATE TEMP TABLE zb_sample (zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION)")
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO zb_sample VALUES (%s, %s, %s)", samples)
            got = run_zone_band_sql(conn, "postgres", 300.0, 5)
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
    _same(got, want)
