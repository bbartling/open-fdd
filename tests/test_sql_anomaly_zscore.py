"""SQL rolling z-score (#1649): sql/analytics/anomaly_zscore.sql == rolling_zscore_flags on the seeded parity dataset.

SQLite always runs (standard library); DuckDB when installed; standalone PostgreSQL when POSTGRES_TEST_URL and
OPENFDD_PG_TEST_DISPOSABLE=1 are set (the parity workflow's postgres job, which fails on a skip).
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest

pd = pytest.importorskip("pandas")

from open_fdd.analytics.anomaly.detectors import dedupe_events, rolling_zscore_flags  # noqa: E402
from open_fdd.analytics.sql_anomaly import (  # noqa: E402
    create_core,
    load_core,
    render_zscore_sql,
    run_zscore_sql,
    zscore_flags_sql,
    zscore_sql_template,
)
from open_fdd.parity import generate  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CASES = [(12, 3.0), (12, 2.0), (48, 2.5)]


def _postgres_configured() -> bool:
    return bool(os.environ.get("POSTGRES_TEST_URL")) and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"


@pytest.fixture(scope="module", params=["basic", "edge"])
def core(request):
    ds = generate(0, 2, 3, request.param)
    points, samples = ds.to_core_rows()
    return [{**p, "site_id": "parity"} for p in points], samples


def _reference(samples, window, threshold):
    by_key: dict[str, list[tuple[int, float]]] = {}
    for _site, key, ts, value in samples:
        by_key.setdefault(key, []).append((ts, value))
    flags, events = set(), set()
    for key, rows in by_key.items():
        rows.sort()
        series = pd.Series([v for _, v in rows], index=[t for t, _ in rows], dtype=float)
        f = rolling_zscore_flags(series, window=window, threshold=threshold)
        e = dedupe_events(f)
        flags |= {(key, int(t)) for t in f.index[f.to_numpy()]}
        events |= {(key, int(t)) for t in e.index[e.to_numpy()]}
    return flags, events


def _ms(value) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return int(ts.value // 1_000_000)


def _check(rows, samples, window, threshold):
    got = {(r["point_key"], _ms(r["ts"])) for r in rows if r["is_anomaly"]}
    events = {(r["point_key"], _ms(r["ts"])) for r in rows if r["is_event"]}
    want, want_events = _reference(samples, window, threshold)
    assert len(rows) == len(samples)
    assert got == want
    assert events == want_events
    return len(want)


def test_packaged_sql_is_the_repo_file():
    repo = (ROOT / "sql" / "analytics" / "anomaly_zscore.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert zscore_sql_template().replace("\r\n", "\n") == repo


def test_render_checks_inputs():
    sql = render_zscore_sql(12, 3.0, site_id="o'brien", point_keys=["a'b"])
    assert "'o''brien'" in sql and "'a''b'" in sql and "11 PRECEDING" in sql and "{" not in sql
    for bad in ({"window": 1}, {"window": 12, "threshold": 0}, {"window": 12, "threshold": float("nan")}):
        with pytest.raises(ValueError):
            render_zscore_sql(**bad)


@pytest.mark.parametrize("window,threshold", CASES)
def test_sqlite_matches_pandas(core, window, threshold):
    points, samples = core
    conn = sqlite3.connect(":memory:")
    try:
        create_core(conn, "sqlite")
        load_core(conn, "sqlite", points, samples)
        rows = run_zscore_sql(conn, "sqlite", window=window, threshold=threshold, site_id="parity")
    finally:
        conn.close()
    n = _check(rows, samples, window, threshold)
    if threshold <= 2.5:
        assert n > 0  # the comparison is not vacuous


@pytest.mark.parametrize("window,threshold", CASES)
def test_duckdb_matches_pandas(core, window, threshold):
    duckdb = pytest.importorskip("duckdb")
    points, samples = core
    conn = duckdb.connect(":memory:")
    try:
        create_core(conn, "duckdb")
        load_core(conn, "duckdb", points, samples)
        rows = run_zscore_sql(conn, "duckdb", window=window, threshold=threshold, site_id="parity")
    finally:
        conn.close()
    _check(rows, samples, window, threshold)


@pytest.mark.skipif(not _postgres_configured(), reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
def test_postgres_zscore_matches_pandas(core):
    psycopg = pytest.importorskip("psycopg")
    points, samples = core
    base = os.environ["POSTGRES_TEST_URL"]
    dbname = f"openfdd_zscore_{secrets.token_hex(6)}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        url = urlunparse(urlparse(base)._replace(path=f"/{dbname}"))
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("SET TIME ZONE 'UTC'")
            create_core(conn, "postgres")
            load_core(conn, "postgres", points, samples)
            for window, threshold in CASES:
                rows = run_zscore_sql(conn, "postgres", window=window, threshold=threshold, site_id="parity")
                _check(rows, samples, window, threshold)
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')


@pytest.mark.parametrize("engine", ["sqlite", "duckdb"])
def test_wide_frame_helper_matches_pandas(engine):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    import numpy as np

    rng = np.random.default_rng(0)
    idx = pd.date_range("2026-01-05", periods=600, freq="5min", tz="UTC")
    frame = pd.DataFrame({"a": rng.normal(20, 1, 600), "b": np.sin(np.arange(600) / 20) + rng.normal(0, 0.05, 600)},
                         index=idx)
    frame.iloc[300, 0] += 8.0
    got = zscore_flags_sql(frame, window=24, threshold=2.5, engine=engine)
    for col in frame.columns:
        want = rolling_zscore_flags(frame[col], window=24, threshold=2.5)
        assert got[col].tolist() == want.tolist()
    assert bool(got.iloc[300, 0])


def test_screen_engine_sql_matches_pandas(tmp_path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("sklearn")
    import numpy as np

    from open_fdd.analytics.anomaly.screen import screen_folder

    rng = np.random.default_rng(1)
    idx = pd.date_range("2026-01-05", periods=2 * 288, freq="5min", tz="UTC")
    folder = tmp_path / "AHU_1"
    folder.mkdir()
    hist = pd.DataFrame({"timestamp_utc": idx.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "SAT": 13 + rng.normal(0, 0.3, len(idx)), "MAT": 18 + rng.normal(0, 0.5, len(idx))})
    hist.loc[400, "SAT"] = 25.0
    hist.to_csv(folder / "history_wide.csv", index=False)
    (folder / "column_map.json").write_text(json.dumps({"equipType": "AHU", "points": {"discharge_air_temperature": "SAT", "mixed_air_temperature": "MAT"}}),
                                            encoding="utf-8")
    # No run proof in this fixture: screen every row on purpose (#1656).
    a = screen_folder(folder, tmp_path / "pandas", methods=["zscore"], top_n=0, max_days=0, activity_policy="ungated")
    b = screen_folder(folder, tmp_path / "sql", methods=["zscore"], top_n=0, max_days=0, engine="sql", activity_policy="ungated")
    pd.testing.assert_frame_equal(a.scoreboard, b.scoreboard)
    assert "Z-score engine: **sql**" in (tmp_path / "sql" / "README.md").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        screen_folder(folder, tmp_path / "x", methods=["zscore"], engine="spark")


def test_wide_frame_helper_keeps_row_identity_with_repeated_timestamps():
    t = pd.to_datetime(["2026-01-05 00:00", "2026-01-05 00:05", "2026-01-05 00:10", "2026-01-05 00:10"], utc=True)
    frame = pd.DataFrame({"a": [0.0, 0.0, 10.0, float("nan")]}, index=t)
    got = zscore_flags_sql(frame, window=3, threshold=1.0, engine="sqlite")
    assert got["a"].tolist() == [False, False, True, False]
    frame.iloc[3, 0] = 1.0
    with pytest.raises(ValueError, match="same millisecond"):
        zscore_flags_sql(frame, window=3, threshold=1.0, engine="sqlite")


# ---- window contract boundaries (#1649): pandas and SQL must agree on every one ---------------------------------------

def _both(values, window, threshold, engine):
    from open_fdd.analytics.anomaly.detectors import rolling_zscore_flags

    idx = pd.date_range("2026-01-05", periods=len(values), freq="5min", tz="UTC")
    frame = pd.DataFrame({"x": values}, index=idx)
    want = rolling_zscore_flags(frame["x"], window=window, threshold=threshold).tolist()
    got = zscore_flags_sql(frame, window=window, threshold=threshold, engine=engine)["x"].tolist()
    assert got == want
    return got


@pytest.mark.parametrize("engine", ["sqlite", "duckdb"])
def test_window_contract_boundaries(engine):
    if engine == "duckdb":
        pytest.importorskip("duckdb")
    # current sample included: window 4 of [0, 0, 0, 1] gives |z| = 1.5 exactly, the (n - 1) / sqrt(n) ceiling
    assert _both([0.0, 0.0, 0.0, 1.0], 4, 1.5, engine) == [False] * 4          # strict: 1.5 is not > 1.5
    assert _both([0.0, 0.0, 0.0, 1.0], 4, 1.4999, engine) == [False] * 3 + [True]
    # a huge spike in a window of 10 cannot reach threshold 3 (ceiling 9 / sqrt(10) = 2.85), in 11 it can (3.015)
    assert not any(_both([20.0] * 9 + [1e6], 10, 3.0, engine))
    assert _both([20.0] * 10 + [1e6], 11, 3.0, engine)[-1]
    # a window that is not full, or has no spread, never flags
    assert not any(_both([0.0, 0.0, 50.0], 4, 0.1, engine))
    assert not any(_both([7.0] * 12, 4, 0.0001, engine))


# ---- #1962: flagged_only pushes the is_anomaly filter into the database (the stress leg shipped 1.5 M rows to the client)
_LEGACY_TAIL = """
SELECT point_key, equipment_id, role, ts, value, z2, is_anomaly,
       CASE WHEN is_anomaly = 1
             AND COALESCE(LAG(is_anomaly) OVER (PARTITION BY point_key ORDER BY ts), 0) = 0
            THEN 1 ELSE 0 END AS is_event
FROM flagged
ORDER BY point_key, ts
"""


def _same_rows(a, b):
    """Rows equal in every column; z2 within 1e-9 (DuckDB's parallel AVG differs in the last bits from run to run)."""
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert x[:5] == y[:5] and x[6:] == y[6:], (x, y)
        assert (x[5] is None) == (y[5] is None)
        if x[5] is not None:
            assert x[5] == pytest.approx(y[5], rel=1e-9, abs=1e-9)


def _conn(engine):
    if engine == "duckdb":
        duckdb = pytest.importorskip("duckdb")
        return duckdb.connect(":memory:")
    return sqlite3.connect(":memory:")


@pytest.fixture(scope="module", params=[0, 1])
def tie_free_core(request):
    # not the edge profile: it repeats (point, timestamp) pairs, and ties make a window's order (so every query version) vary
    # from run to run, which a row-for-row comparison cannot use
    points, samples = generate(request.param, 2, 3, "basic").to_core_rows()
    return [{**p, "site_id": "parity"} for p in points], samples


@pytest.mark.parametrize("engine", ["sqlite", "duckdb"])
@pytest.mark.parametrize("window,threshold", CASES)
def test_flagged_only_and_events_match_the_pre_1962_query(tie_free_core, engine, window, threshold):
    points, samples = tie_free_core
    conn = _conn(engine)
    try:
        create_core(conn, engine)
        load_core(conn, engine, points, samples)
        new_full = render_zscore_sql(window, threshold, site_id="parity")
        legacy = new_full.split(",\nevents AS (")[0] + _LEGACY_TAIL   # the query as it was before the events CTE
        old = conn.execute(legacy).fetchall()
        full = conn.execute(new_full).fetchall()
        only = conn.execute(render_zscore_sql(window, threshold, site_id="parity", flagged_only=True)).fetchall()
    finally:
        conn.close()
    assert len(full) == len(samples)
    _same_rows(full, old)
    _same_rows(only, [r for r in old if r[6] == 1])      # same rows, same order, same is_event on every flagged row
    assert any(r[6] for r in old) or window == 48        # the datasets do flag (a vacuous pass would be useless)


def test_flagged_only_helper_returns_only_flags():
    ds = generate(0, 2, 3, "edge")
    points, samples = ds.to_core_rows()
    points = [{**p, "site_id": "parity"} for p in points]
    conn = sqlite3.connect(":memory:")
    try:
        create_core(conn, "sqlite")
        load_core(conn, "sqlite", points, samples)
        all_rows = run_zscore_sql(conn, "sqlite", window=12, threshold=2.0, site_id="parity")
        flagged = run_zscore_sql(conn, "sqlite", window=12, threshold=2.0, site_id="parity", flagged_only=True)
    finally:
        conn.close()
    assert flagged and all(r["is_anomaly"] == 1 for r in flagged)
    assert flagged == [r for r in all_rows if r["is_anomaly"]]
    assert "WHERE is_anomaly = 1" in render_zscore_sql(12, 3.0, flagged_only=True)
