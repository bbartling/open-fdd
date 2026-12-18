"""Zone satisfied fraction: ``sql/analytics/zone_satisfied_fraction.sql`` and its pandas twin.

Per grid timestamp, the fraction (0-1) of a site's VAV zones whose ``zone_air_temperature`` (degC) is inside the zone
band ``[lo, hi]`` (both edges inclusive). A zone counts only while its latest sample at or before the timestamp is no
older than ``max_gap_seconds`` (as-of backward, 3600 s = MAX_GAP_HOURS, the run-proof convention of
``sql/fdd/run_proof.json``). Fewer valid zones at a timestamp than ``min_valid_zones(n_zones, min_valid_share)`` (default
share 0.5 of the zones the scope serves, at least one) gives ``None`` (unknown, never 0 or 1); share 0 keeps any valid zone. It is the input
``zone_satisfied_fraction`` of SCHED-MOTOR-OFFHRS, supplied by the FDD hook, not read from a point.

The packaged copy ``open_fdd/data/zone_satisfied_fraction.sql`` is byte-identical to the repo file (a test checks it).
:func:`zone_satisfied_fraction_sql` runs it in-process on SQLite or DuckDB; the hook runs the same text on Node DuckDB
and on Timescale. :func:`zone_satisfied_fraction_pandas` is the reference.
"""

from __future__ import annotations

import math
from importlib import resources
from typing import Any, Iterable

import numpy as np
import pandas as pd

from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
from open_fdd.analytics.sql_anomaly import normalize_engine
from open_fdd.analytics.template_expand import expand_includes

COLUMNS = ("t_ms", "n_valid", "n_satisfied", "zone_satisfied_fraction")
DEFAULT_MIN_VALID_SHARE = 0.5


def min_valid_zones(n_zones: int | None, min_valid_share: float = DEFAULT_MIN_VALID_SHARE) -> int:
    """Fewest valid zones that may decide a time step: ``ceil(share * n_zones)``, at least 1 (1e-9 guards float error).

    ``n_zones`` is the number of zones the scope serves (not the number with samples); ``None`` or 0 gives 1.
    Mirrored by ``minValidZones`` in ``nf-app/hooks/lib/sql-analytics.js``.
    """
    share = _finite("min_valid_share", min_valid_share)
    if share < 0 or share > 1:
        raise ValueError("min_valid_share must be between 0 and 1")
    n = 0 if n_zones is None else int(n_zones)
    if n < 0:
        raise ValueError("n_zones must not be negative")
    return max(1, math.ceil(share * n - 1e-9))


def zone_fraction_sql_template() -> str:
    """The packaged SQL template (with ``{placeholders}``)."""
    return resources.files("open_fdd").joinpath("data/zone_satisfied_fraction.sql").read_text(encoding="utf-8")


def _finite(name: str, value: float) -> float:
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f"{name} must be finite")
    return v


def _check_band(lo: float, hi: float, max_gap_seconds: float) -> tuple[float, float, int]:
    lo, hi = _finite("lo", lo), _finite("hi", hi)
    if lo > hi:
        raise ValueError("lo must not be above hi")
    gap = _finite("max_gap_seconds", max_gap_seconds)
    if gap <= 0:
        raise ValueError("max_gap_seconds must be a positive number")
    return lo, hi, int(round(gap * 1000.0))


def render_zone_fraction_sql(lo: float, hi: float, max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
                             n_zones: int | None = None, min_valid_share: float = DEFAULT_MIN_VALID_SHARE) -> str:
    """The query with checked literals: comment lines dropped, ``{lo}`` / ``{hi}`` (Python repr floats), ``{max_gap_ms}``, ``{min_valid}``."""
    lo, hi, gap_ms = _check_band(lo, hi, max_gap_seconds)
    min_valid = min_valid_zones(n_zones, min_valid_share)
    raw = expand_includes(zone_fraction_sql_template(), "zone_satisfied_fraction")
    body = "\n".join(ln for ln in raw.splitlines() if not ln.lstrip().startswith("--"))
    return body.format(lo=repr(lo), hi=repr(hi), max_gap_ms=gap_ms, min_valid=min_valid)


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


def _zone_valid_satisfied_counts(
    samples: Iterable[tuple] | pd.DataFrame,
    grid: Iterable[int],
    lo: float,
    hi: float,
    max_gap_seconds: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per grid timestamp: count valid zones (as-of, age limit) and satisfied zones inside [lo, hi]."""
    lo, hi, gap_ms = _check_band(lo, hi, max_gap_seconds)
    t = np.array(sorted({int(x) for x in grid}), dtype="int64")
    n_valid = np.zeros(len(t), dtype="int64")
    n_sat = np.zeros(len(t), dtype="int64")
    df = _clean(samples)
    for _zone, g in df.groupby("zone_key", sort=True):
        per = g.groupby("ts_ms", sort=True)["value"].mean()
        ts = per.index.to_numpy(dtype="int64")
        vals = per.to_numpy(dtype=float)
        idx = np.searchsorted(ts, t, side="right") - 1
        ok = idx >= 0
        age = np.where(ok, t - ts[np.clip(idx, 0, None)], 0)
        valid = ok & (age <= gap_ms)
        v = vals[np.clip(idx, 0, None)]
        n_valid += valid.astype("int64")
        n_sat += (valid & (v >= lo) & (v <= hi)).astype("int64")
    return t, n_valid, n_sat


def _zone_satisfied_fraction_values(
    n_valid: np.ndarray,
    n_sat: np.ndarray,
    min_valid: int,
) -> np.ndarray:
    """Fraction in [0, 1] when enough valid zones; otherwise missing (never 0 or 1 by default)."""
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n_valid >= min_valid, n_sat / np.maximum(n_valid, 1), np.nan)


def zone_satisfied_fraction_pandas(
    samples: Iterable[tuple] | pd.DataFrame,
    grid: Iterable[int],
    lo: float,
    hi: float,
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    n_zones: int | None = None,
    min_valid_share: float = DEFAULT_MIN_VALID_SHARE,
) -> pd.DataFrame:
    """The reference: columns :data:`COLUMNS`, one row per grid timestamp (sorted, duplicates kept once)."""
    min_valid = min_valid_zones(n_zones, min_valid_share)
    t, n_valid, n_sat = _zone_valid_satisfied_counts(samples, grid, lo, hi, max_gap_seconds)
    frac = _zone_satisfied_fraction_values(n_valid, n_sat, min_valid)
    out = pd.DataFrame({"t_ms": t, "n_valid": n_valid, "n_satisfied": n_sat, "zone_satisfied_fraction": frac})
    out["zone_satisfied_fraction"] = pd.Series([float(f) if n >= min_valid else None for f, n in zip(frac, n_valid)], dtype=object, index=out.index)
    return out


def load_zone_relations(conn: Any, engine: str, samples: Iterable[tuple] | pd.DataFrame, grid: Iterable[int]) -> None:
    """Create ``zsf_sample`` and ``zsf_grid`` (session temp tables) on a SQLite or DuckDB connection and fill them."""
    engine = normalize_engine(engine)
    df = _clean(samples)
    t = sorted({int(x) for x in grid})
    conn.execute("DROP TABLE IF EXISTS zsf_sample")
    conn.execute("DROP TABLE IF EXISTS zsf_grid")
    kind = "TABLE" if engine == "datafusion" else "TEMP TABLE"
    conn.execute(f"CREATE {kind} zsf_sample (zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION)")
    conn.execute(f"CREATE {kind} zsf_grid (t_ms BIGINT)")
    rows = [(str(z), int(a), float(v)) for z, a, v in df.itertuples(index=False)]
    if rows:
        conn.executemany("INSERT INTO zsf_sample VALUES (?, ?, ?)", rows)
    if t:
        conn.executemany("INSERT INTO zsf_grid VALUES (?)", [(x,) for x in t])


def run_zone_fraction_sql(conn: Any, engine: str, lo: float, hi: float, max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
                          n_zones: int | None = None, min_valid_share: float = DEFAULT_MIN_VALID_SHARE) -> pd.DataFrame:
    """Run the query on a connection that already has ``zsf_sample`` and ``zsf_grid`` (any engine, DB-API cursor)."""
    engine = normalize_engine(engine)
    sql = render_zone_fraction_sql(lo, hi, max_gap_seconds, n_zones, min_valid_share)
    if engine == "postgres":
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    else:
        rows = conn.execute(sql).fetchall()
    out = pd.DataFrame(rows, columns=list(COLUMNS))
    out["t_ms"] = out["t_ms"].astype("int64")
    out["n_valid"] = out["n_valid"].astype("int64")
    out["n_satisfied"] = out["n_satisfied"].fillna(0).astype("int64")
    out["zone_satisfied_fraction"] = pd.Series([None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)
                                                for x in out["zone_satisfied_fraction"]], dtype=object, index=out.index)
    return out


def zone_satisfied_fraction_sql(
    samples: Iterable[tuple] | pd.DataFrame,
    grid: Iterable[int],
    lo: float,
    hi: float,
    max_gap_seconds: float = ELAPSED_MAX_GAP_SECONDS,
    engine: str = "duckdb",
    n_zones: int | None = None,
    min_valid_share: float = DEFAULT_MIN_VALID_SHARE,
) -> pd.DataFrame:
    """The SQL on an in-process SQLite or DuckDB database; the same columns as the pandas twin."""
    engine = normalize_engine(engine)
    if engine == "sqlite":
        import sqlite3

        conn = sqlite3.connect(":memory:")
    elif engine == "duckdb":
        import duckdb

        conn = duckdb.connect(":memory:")
    else:
        raise ValueError("zone_satisfied_fraction_sql runs in-process on sqlite or duckdb")
    try:
        load_zone_relations(conn, engine, samples, grid)
        return run_zone_fraction_sql(conn, engine, lo, hi, max_gap_seconds, n_zones, min_valid_share)
    finally:
        conn.close()
