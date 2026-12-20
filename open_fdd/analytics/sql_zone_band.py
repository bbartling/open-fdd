"""Zone temperature percentile band: ``sql/analytics/zone_percentile_band.sql`` and its pandas twin.

Per time bucket (UTC epoch ms, bucket start): the number of zones reporting and their 10th / 50th / 90th percentile
zone air temperature (degC), linear interpolation type 7 (pandas ``quantile``, as ``box_plot_stats.sql``). A bucket with
fewer than ``ZONE_BAND_MIN_ZONES`` zones has no band (``None``). The samples of one zone in one bucket are averaged. The
Overview all-zones chart reads this from the analytics hook; the browser only draws.

The packaged copy ``open_fdd/data/zone_percentile_band.sql`` is byte-identical to the repo file (a test checks it).
:func:`zone_band_sql` runs it in-process on SQLite or DuckDB; the hook runs the same text on Node DuckDB.
:func:`zone_band_pandas` is the reference.
"""

from __future__ import annotations

import math
from importlib import resources
from typing import Any, Iterable

import numpy as np
import pandas as pd

from open_fdd.analytics.sql_anomaly import normalize_engine
from open_fdd.analytics.template_expand import expand_template

COLUMNS = ("t_ms", "n", "p10", "p50", "p90")
#: percentiles across fewer zones mean nothing: no band
ZONE_BAND_MIN_ZONES = 5
_QUANTILES = (("p10", 0.1), ("p50", 0.5), ("p90", 0.9))


def zone_band_sql_template() -> str:
    """The packaged SQL template (with ``{placeholders}``)."""
    return resources.files("open_fdd").joinpath("data/zone_percentile_band.sql").read_text(encoding="utf-8")


def _check(bucket_seconds: float, min_zones: int) -> tuple[int, int]:
    b = float(bucket_seconds)
    if not math.isfinite(b) or b <= 0 or int(round(b * 1000.0)) <= 0:
        raise ValueError("bucket_seconds must be a positive number")
    m = int(min_zones)
    if m < 1:
        raise ValueError("min_zones must be at least 1")
    return int(round(b * 1000.0)), m


def render_zone_band_sql(bucket_seconds: float, min_zones: int = ZONE_BAND_MIN_ZONES) -> str:
    """The query with checked literals: comment lines dropped, ``{bucket_ms}`` and ``{min_zones}``."""
    bucket_ms, m = _check(bucket_seconds, min_zones)
    body = expand_template(zone_band_sql_template(), "zone_percentile_band.sql")
    return body.format(bucket_ms=bucket_ms, min_zones=m)


def _clean(samples: Iterable[tuple] | pd.DataFrame) -> pd.DataFrame:
    """(zone_key, ts_ms, value) rows with finite values only; non-finite readings are not samples."""
    df = samples.copy() if isinstance(samples, pd.DataFrame) else pd.DataFrame(list(samples), columns=["zone_key", "ts_ms", "value"])
    if df.empty:
        return pd.DataFrame({"zone_key": pd.Series(dtype=str), "ts_ms": pd.Series(dtype="int64"), "value": pd.Series(dtype=float)})
    df = df[["zone_key", "ts_ms", "value"]].copy()
    df["zone_key"] = df["zone_key"].astype(str)
    df["ts_ms"] = df["ts_ms"].astype("int64")
    df["value"] = pd.to_numeric(df["value"], errors="coerce").astype(float)
    return df[np.isfinite(df["value"].to_numpy())].reset_index(drop=True)


def _frame(rows: list[tuple]) -> pd.DataFrame:
    out = pd.DataFrame(rows, columns=list(COLUMNS))
    out["t_ms"] = out["t_ms"].astype("int64")
    out["n"] = out["n"].astype("int64")
    for c, _ in _QUANTILES:
        out[c] = pd.Series([None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x) for x in out[c]], dtype=object, index=out.index)
    return out


def zone_band_pandas(samples: Iterable[tuple] | pd.DataFrame, bucket_seconds: float, min_zones: int = ZONE_BAND_MIN_ZONES) -> pd.DataFrame:
    """The reference: columns :data:`COLUMNS`, one row per bucket that has a sample (sorted by ``t_ms``)."""
    bucket_ms, m = _check(bucket_seconds, min_zones)
    df = _clean(samples)
    rows: list[tuple] = []
    if len(df):
        df["t_ms"] = df["ts_ms"] - df["ts_ms"] % bucket_ms
        per = df.groupby(["t_ms", "zone_key"], sort=True)["value"].mean().reset_index()
        for t, g in per.groupby("t_ms", sort=True):
            v = g["value"].to_numpy(dtype=float)
            n = len(v)
            q = [float(np.quantile(v, p)) if n >= m else None for _, p in _QUANTILES]
            rows.append((int(t), n, *q))
    return _frame(rows)


def load_zone_band_relation(conn: Any, engine: str, samples: Iterable[tuple] | pd.DataFrame) -> None:
    """Create ``zb_sample`` (a session temp table) on a SQLite or DuckDB connection and fill it."""
    normalize_engine(engine)
    df = _clean(samples)
    conn.execute("DROP TABLE IF EXISTS zb_sample")
    kind = "TABLE" if engine == "datafusion" else "TEMP TABLE"
    conn.execute(f"CREATE {kind} zb_sample (zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION)")
    rows = [(str(z), int(a), float(v)) for z, a, v in df.itertuples(index=False)]
    if rows:
        conn.executemany("INSERT INTO zb_sample VALUES (?, ?, ?)", rows)


def run_zone_band_sql(conn: Any, engine: str, bucket_seconds: float, min_zones: int = ZONE_BAND_MIN_ZONES) -> pd.DataFrame:
    """Run the query on a connection that already has ``zb_sample`` (any engine, DB-API cursor)."""
    engine = normalize_engine(engine)
    sql = render_zone_band_sql(bucket_seconds, min_zones)
    if engine == "postgres":
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    else:
        rows = conn.execute(sql).fetchall()
    return _frame([tuple(r) for r in rows])


def zone_band_sql(samples: Iterable[tuple] | pd.DataFrame, bucket_seconds: float, min_zones: int = ZONE_BAND_MIN_ZONES,
                  engine: str = "duckdb") -> pd.DataFrame:
    """The SQL on an in-process SQLite or DuckDB database; the same columns as the pandas twin."""
    engine = normalize_engine(engine)
    if engine == "sqlite":
        import sqlite3

        conn = sqlite3.connect(":memory:")
    elif engine == "duckdb":
        import duckdb

        conn = duckdb.connect(":memory:")
    else:
        raise ValueError("zone_band_sql runs in-process on sqlite or duckdb")
    try:
        load_zone_band_relation(conn, engine, samples)
        return run_zone_band_sql(conn, engine, bucket_seconds, min_zones)
    finally:
        conn.close()
