"""Analytics leg of the stress run (#1957): every ``sql/analytics/*.sql`` query on the generated parity dataset, SQL == pandas twin.

``stress.py --analytics`` calls :func:`run_analytics`. For each query it renders and runs the SQL through its renderer in
``open_fdd/analytics/sql_*.py`` on each requested engine (DuckDB in-process, PostgreSQL when ``POSTGRES_TEST_URL`` and
``OPENFDD_PG_TEST_DISPOSABLE=1`` are set; each run uses its own throwaway database) and compares the rows with the pandas
twin, within the tolerance the query's unit test (``tests/test_sql_*.py``) uses. The data are the same generated dataset the
FDD leg uses (``open_fdd.parity``), so every query sees the size the stress run asks for.

Report per query and engine: verdict (match / mismatch / error), SQL wall time (render + run; the load is reported per
engine), rows. ``SKIPPED`` lists a query the leg does not exercise, with the reason; a test fails when a
``sql/analytics/*.sql`` is in neither ``CASES`` nor ``SKIPPED``. DuckDB-Parquet does not apply: these queries read the
``fdd.point`` / ``fdd.input_sample`` core, not the Parquet history the rule pack reads.
"""
from __future__ import annotations

import calendar
import math
import os
import secrets
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse, urlunparse

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]      # the checkout: used only by the repo-side coverage guard

from open_fdd.analytics import box_plot as bp  # noqa: E402
from open_fdd.analytics import point_stats as ps  # noqa: E402
from open_fdd.analytics import sql_bas_web as sbw  # noqa: E402
from open_fdd.analytics import sql_box_plot as sbp  # noqa: E402
from open_fdd.analytics import sql_economizer as sec  # noqa: E402
from open_fdd.analytics import sql_mech_cooling as smc  # noqa: E402
from open_fdd.analytics import sql_point_stats as sps  # noqa: E402
from open_fdd.analytics import sql_reset_scatter as srs  # noqa: E402
from open_fdd.analytics import sql_runtime as srt  # noqa: E402
from open_fdd.analytics import sql_zone_band as szb  # noqa: E402
from open_fdd.analytics import sql_zone_fraction as szf  # noqa: E402
from open_fdd.analytics.anomaly.detectors import rolling_zscore_flags  # noqa: E402
from open_fdd.analytics.core import economizer_free_cooling_diagnostics, mech_cooling_oat_bins  # noqa: E402
from open_fdd.analytics.motor_runtime import weekly_motor_hours  # noqa: E402
from open_fdd.analytics.sql_anomaly import create_core, load_core, run_zscore_sql  # noqa: E402
from open_fdd.analytics.weather_resolver import bas_vs_web_oat_stats, default_web_max_age_seconds  # noqa: E402

SITE = "parity"
H = 3_600_000
DAY = 24 * H
ENGINES = ("duckdb", "postgres", "datafusion")  # sqlite is also accepted by run_analytics (the unit tests cover it)
SKIPPED: dict[str, str] = {}            # query -> reason it is not exercised at stress size (none today)

_ANALYTICS_LEG_ENGINES = frozenset({"duckdb", "postgres", "sqlite", "datafusion"})


def analytics_engines_from_stress_cli(engine_list: list[str]) -> list[str]:
    """Map ``stress.py --engines`` names to analytics leg engine ids (no silent duckdb fallback)."""
    out: list[str] = []
    for e in engine_list:
        if e.startswith("duckdb"):
            out.append("duckdb")
        elif e in _ANALYTICS_LEG_ENGINES:
            out.append(e)
    return list(dict.fromkeys(out))

# (rel, abs): |a - b| <= max(rel * max(|a|, |b|), abs); the value the query's unit test uses
TOL_POINT_STATS = (1e-12, 1e-9)         # test_sql_point_stats.py
TOL_ABS = (0.0, 1e-9)                   # bas_web, reset scatter, motor runtime, zone band
TOL_ZONE_FRACTION = (0.0, 1e-12)
TOL_BOX = (0.0, 1.5e-6)                 # both sides round to 6 decimals
TOL_FRAME = (1e-5, 1e-8)                # pd.testing.assert_frame_equal defaults (economizer, mech cooling)


def postgres_configured() -> bool:
    return bool(os.environ.get("POSTGRES_TEST_URL")) and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"


# ---------------------------------------------------------------------------------------------------- data
def _ms(index) -> np.ndarray:
    return (pd.DatetimeIndex(index).tz_convert("UTC").as_unit("ns").asi8 // 1_000_000).astype("int64")


def _to_ms(v) -> int:
    """Epoch ms of an int or a (naive = UTC) datetime, as the engines return ``ts``."""
    if hasattr(v, "utctimetuple"):
        return calendar.timegm(v.utctimetuple()) * 1000 + v.microsecond // 1000
    return int(v)


class Ctx:
    """The dataset as the shapes the analytics need; everything is built once and shared by all engines."""

    def __init__(self, ds):
        self.ds = ds
        self.points, self.samples = ds.to_core_rows(SITE)
        pk = {p["point_key"]: p for p in self.points}
        self.long = pd.DataFrame(
            [(k, pk[k]["equipment_id"], pk[k]["role"], int(t), v) for _s, k, t, v in self.samples],
            columns=list(ps.LONG_COLUMNS))
        self.long["value"] = self.long["value"].astype(float)
        self._add_stress_extras()
        self.points_df = pd.DataFrame([{"point_key": p["point_key"], "equipment_id": p["equipment_id"], "role": p["role"]}
                                       for p in self.points])
        self.equips = [e["id"] for e in ds.model["equipment"]]
        self.t0, self.t1 = int(self.long["ts_ms"].min()), int(self.long["ts_ms"].max())
        self._series: dict[str, pd.Series] = {}

    def _add_stress_extras(self) -> None:
        """Three deterministic points the generator does not make, so three queries return rows instead of none: a meter that
        steps every day (mv_change_point_daily), a zone temperature with a spike every 60th sample (box_plot_outliers) and a
        second fan status point on one equipment (motor_weekly_runtime_skipped: an ambiguous binding). Keys start ``stress-``."""
        eq = ds_eq = self.points[0]["equipment_id"]
        src = self.long
        extras = []

        def add(key, role, frame):
            self.points.append({"site_id": SITE, "point_key": key, "equipment_id": eq, "role": role})
            frame = frame.assign(point_key=key, equipment_id=eq, role=role)
            extras.append(frame[list(ps.LONG_COLUMNS)])
            self.samples.extend((SITE, key, int(t), float(v)) for t, v in zip(frame["ts_ms"], frame["value"]))

        zone = src[(src["equipment_id"] == ds_eq) & (src["role"] == "zone_air_temperature")
                   & ~src["point_key"].str.startswith("series-")].sort_values("ts_ms")
        fan = src[(src["equipment_id"] == ds_eq) & (src["role"] == "supply_fan_operating_status")].sort_values("ts_ms")
        if len(zone):
            sp = zone.copy()
            sp["value"] = np.where(np.arange(len(sp)) % 60 == 59, sp["value"] + 40.0, sp["value"])
            add("stress-zone-spikes", "zone_air_temperature", sp)
            day = (zone["ts_ms"] // DAY).to_numpy()
            add("stress-meter-steps", "electric_power", zone.assign(value=10.0 * (1 + 3 * (day % 2))))
        if len(fan):
            add("stress-fan-status-2", "supply_fan_operating_status", fan)
        if extras:
            self.long = pd.concat([self.long, *extras], ignore_index=True)

    def key(self, eq: str, role: str) -> str:
        return f"{eq}/{role}"

    def series(self, key: str) -> pd.Series:
        if key not in self._series:
            d = self.long[self.long["point_key"] == key].sort_values("ts_ms")
            # Edge profile may repeat a stamp (exact dupes or jitter collisions); match pandas_ref equip_frame ingest.
            d = d.drop_duplicates(subset=["ts_ms"], keep="last")
            self._series[key] = pd.Series(d["value"].to_numpy(), index=pd.to_datetime(d["ts_ms"].to_numpy(), unit="ms", utc=True))
        return self._series[key]

    def frames(self, roles: tuple[str, ...], eq_type: str = "AHU"):
        """Wide per-equipment frames (UTC index, columns = the roles present) and the identity role map."""
        have = {c["name"] for c in self.ds.history_columns}
        cols = [r for r in roles if r in have]
        by: dict[str, list[dict]] = {}
        for row in self.ds.history:
            by.setdefault(row["equipment_id"], []).append(row)
        frames, rmap = {}, {}
        for eq, rows in by.items():
            idx = pd.to_datetime([r["ts"] for r in rows], unit="ms", utc=True)
            df = pd.DataFrame({c: pd.to_numeric(pd.Series([r.get(c) for r in rows], dtype=object), errors="coerce") for c in cols})
            df.index = idx
            df = df.sort_index(kind="stable")
            df = df[~df.index.duplicated(keep="last")]
            df.attrs["equipment_type"] = eq_type
            frames[eq], rmap[eq] = df, {c: c for c in cols}
        return frames, rmap

    def occupied(self) -> list[tuple[int, int]]:
        d0 = self.t0 - (self.t0 % DAY)
        return [(d + 7 * H, d + 18 * H) for d in range(d0, self.t1 + DAY, DAY)]

    def zone_rows(self) -> list[tuple[str, int, float]]:
        z = self.long[self.long["role"] == "zone_air_temperature"]
        return list(zip(z["point_key"], z["ts_ms"].astype(int), z["value"].astype(float)))


# ---------------------------------------------------------------------------------------------------- engines
@contextmanager
def database(engine: str, points=None, samples=None):
    """A connection with the core (``fdd.point`` + ``fdd.input_sample``) loaded when ``points`` is given; closed after."""
    if engine == "postgres":
        import psycopg

        base = os.environ["POSTGRES_TEST_URL"]
        name = f"openfdd_analytics_{secrets.token_hex(6)}"
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{name}"')
        try:
            url = urlunparse(urlparse(base)._replace(path=f"/{name}"))
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute("SET TIME ZONE 'UTC'")
                if points is not None:
                    create_core(conn, "postgres")
                    load_core(conn, "postgres", points, samples)
                yield conn
        finally:
            with psycopg.connect(base, autocommit=True) as admin:
                admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        return
    if engine == "duckdb":
        import duckdb

        conn = duckdb.connect(":memory:")
    elif engine == "datafusion":
        from open_fdd.parity.datafusion_analytics_conn import connect_analytics

        conn = connect_analytics()
    else:
        import sqlite3

        conn = sqlite3.connect(":memory:")
    try:
        if points is not None:
            create_core(conn, engine)
            load_core(conn, engine, points, samples)
        yield conn
    finally:
        conn.close()


def load_relation(conn, engine: str, table: str, columns: str, rows: list[tuple]) -> None:
    """A session temp table (the zone queries read ``zb_sample`` / ``zsf_sample`` / ``zsf_grid``); PostgreSQL uses COPY."""
    conn.execute(f"DROP TABLE IF EXISTS {table}")
    temp = "" if engine == "datafusion" else "TEMP "
    conn.execute(f"CREATE {temp}TABLE {table} ({columns})")
    if not rows:
        return
    if engine == "postgres":
        with conn.cursor() as cur, cur.copy(f"COPY {table} FROM STDIN") as cp:
            for r in rows:
                cp.write_row(r)
    else:
        conn.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)


# ---------------------------------------------------------------------------------------------------- compare
def _num(x):
    return float(x) if isinstance(x, (Decimal, np.floating, np.integer, bool, np.bool_)) else x


def _null(x) -> bool:
    return x is None or x is pd.NA or (isinstance(x, float) and math.isnan(x))


def _frame_key_tuples(df: pd.DataFrame, key: list[str]) -> list[tuple]:
    return [tuple(row) for row in df[key].itertuples(index=False, name=None)]


def compare_frames(sql: pd.DataFrame, pan: pd.DataFrame, key: list[str], cols: list[str] | None, tol: tuple[float, float]) -> list[str]:
    """Differences (empty = match): the same keys, and the same values in ``cols`` (default: every shared column).

    Identity is checked before sorting or value comparison: duplicate, missing, and invented keys fail first.
    """
    if sql.empty and pan.empty:
        return []                       # nothing returned by either side (the report flags it as empty)
    for name, df in (("SQL", sql), ("pandas", pan)):
        miss = [k for k in key if k not in df.columns]
        if miss:
            return [f"{name} result lacks key column(s) {miss}"]
    if sql.duplicated(key).any() or pan.duplicated(key).any():
        return [f"duplicate key rows (SQL {int(sql.duplicated(key).sum())}, pandas {int(pan.duplicated(key).sum())})"]
    sql_keys, pan_keys = set(_frame_key_tuples(sql, key)), set(_frame_key_tuples(pan, key))
    missing, invented = sorted(pan_keys - sql_keys), sorted(sql_keys - pan_keys)
    if missing or invented:
        msgs = []
        if missing:
            msgs.append(f"missing keys {missing[:5]}")
        if invented:
            msgs.append(f"invented keys {invented[:5]}")
        return msgs
    if len(sql) != len(pan):
        return [f"row counts differ: SQL {len(sql)} vs pandas {len(pan)}"]
    a = sql.sort_values(key, kind="stable").reset_index(drop=True)
    b = pan.sort_values(key, kind="stable").reset_index(drop=True)
    for k in key:
        if [str(_num(x)) for x in a[k]] != [str(_num(x)) for x in b[k]]:
            bad = next(i for i, (x, y) in enumerate(zip(a[k], b[k])) if str(_num(x)) != str(_num(y)))
            return [f"keys differ at sorted row {bad}: {k} SQL {a[k][bad]!r} vs pandas {b[k][bad]!r}"]
    cols = cols if cols is not None else [c for c in a.columns if c in b.columns and c not in key]
    rel, absol = tol
    out: list[str] = []
    for c in cols:
        for i, (x, y) in enumerate(zip(a[c], b[c])):
            x, y = _num(x), _num(y)
            if _null(x) or _null(y):
                bad = _null(x) != _null(y)
            elif isinstance(x, float) and isinstance(y, float):
                bad = abs(x - y) > max(rel * max(abs(x), abs(y)), absol)
            else:
                bad = x != y
            if bad:
                out.append(f"{c} at {[a[k][i] for k in key]}: SQL {x!r} vs pandas {y!r}")
                break
        if len(out) >= 5:
            break
    return out


# ---------------------------------------------------------------------------------------------------- cases
@dataclass
class Case:
    name: str
    run: Callable[[Ctx, Any, str, Any], pd.DataFrame]       # (ctx, conn, engine, prepared) -> SQL result
    ref: Callable[[Ctx, Any], pd.DataFrame]                 # (ctx, prepared) -> pandas twin
    key: list[str]
    cols: list[str] | None = None
    tol: tuple[float, float] = TOL_POINT_STATS
    prepare: Callable[[Ctx], Any] | None = None             # own inputs; returns a dict (see below) or None for the shared core
    notes: str = ""


CASES: dict[str, Case] = {}


def case(name, key, *, cols=None, tol=TOL_POINT_STATS, prepare=None, ref=None, notes=""):
    """Register ``run`` as the SQL side of ``name``. ``prepare(ctx)`` returns ``{"core": (points, samples)}`` for a query that
    needs its own core, or ``{"load": fn(conn, engine)}`` for one that reads session tables, plus anything its sides share."""
    def deco(run):
        CASES[name] = Case(name, run, ref, key, cols, tol, prepare, notes)
        return run
    return deco


def _frame(rows) -> pd.DataFrame:
    return rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)


def _ref(name):
    def deco(fn):
        CASES[name].ref = fn
        return fn
    return deco


# ---- per-point statistics (sql_point_stats.py / point_stats.py)
@case("sensor_stats", ["point_key"])
def _(c, conn, eng, p):
    return _frame(sps.run_sensor_stats_sql(conn, eng, site_id=SITE))


@_ref("sensor_stats")
def _(c, p):
    return ps.sensor_stats(c.long)


@case("diurnal_hourly", ["point_key", "hour_utc"])
def _(c, conn, eng, p):
    return _frame(sps.run_diurnal_sql(conn, eng, site_id=SITE))


@_ref("diurnal_hourly")
def _(c, p):
    return ps.diurnal_hourly(c.long)


@case("setpoints_latest", ["point_key"])
def _(c, conn, eng, p):
    return _frame(sps.run_setpoints_sql(conn, eng, site_id=SITE))


@_ref("setpoints_latest")
def _(c, p):
    return ps.latest_setpoints(c.long, sps.default_setpoint_roles())


ROLES_TS = ["zone_air_temperature", "discharge_air_temperature", "discharge_air_static_pressure"]


@case("role_timeseries", ["point_key", "t"], cols=["role", "value"])
def _(c, conn, eng, p):
    return _frame(sps.run_role_timeseries_sql(conn, eng, ROLES_TS, site_id=SITE))


@_ref("role_timeseries")
def _(c, p):
    return ps.role_timeseries(c.long, ROLES_TS)


@case("anomaly_series_coverage", ["point_key"])
def _(c, conn, eng, p):
    return _frame(sps.run_anomaly_coverage_sql(conn, eng, site_id=SITE))


@_ref("anomaly_series_coverage")
def _(c, p):
    return ps.anomaly_coverage(c.points_df, c.long)


@case("pid_hunting_proxy", ["point_key"])
def _(c, conn, eng, p):
    return _frame(sps.run_pid_hunting_sql(conn, eng, site_id=SITE))


@_ref("pid_hunting_proxy")
def _(c, p):
    return ps.pid_hunting_proxy(c.long)


@case("meter_daily", ["point_key", "day_ms"])
def _(c, conn, eng, p):
    return _frame(sps.run_meter_daily_sql(conn, eng, site_id=SITE))


@_ref("meter_daily")
def _(c, p):
    return ps.meter_daily(c.long)


@case("mv_change_point_daily", ["point_key", "day_ms"])
def _(c, conn, eng, p):
    return _frame(sps.run_mv_change_point_sql(conn, eng, site_id=SITE))


@_ref("mv_change_point_daily")
def _(c, p):
    return ps.mv_change_points(c.long)


@case("zone_comfort", ["point_key"])
def _(c, conn, eng, p):
    return _frame(sps.run_zone_comfort_sql(conn, eng, c.occupied(), lo_c=21.0, hi_c=24.0, site_id=SITE))


@_ref("zone_comfort")
def _(c, p):
    return ps.zone_comfort(c.long, c.occupied(), lo_c=21.0, hi_c=24.0)


# ---- rolling z-score (flags: the sample timestamps each side flags)
ZWINDOW, ZTHRESHOLD = 12, 3.0


@case("anomaly_zscore", ["point_key", "ts_ms"], tol=(0.0, 0.0))
def _(c, conn, eng, p):
    rows = run_zscore_sql(conn, eng, window=ZWINDOW, threshold=ZTHRESHOLD, site_id=SITE, flagged_only=True)
    return pd.DataFrame([{"point_key": r["point_key"], "ts_ms": _to_ms(r["ts"])} for r in rows if r["is_anomaly"]],
                        columns=["point_key", "ts_ms"])


@_ref("anomaly_zscore")
def _(c, p):
    out = []
    for key, g in c.long.dropna(subset=["value"]).groupby("point_key", sort=False):
        g = g.sort_values("ts_ms")
        s = pd.Series(g["value"].to_numpy(), index=g["ts_ms"].to_numpy())
        f = rolling_zscore_flags(s, window=ZWINDOW, threshold=ZTHRESHOLD)
        out += [{"point_key": key, "ts_ms": int(t)} for t in f.index[f.to_numpy()]]
    return pd.DataFrame(out, columns=["point_key", "ts_ms"])


# ---- box plot (needs the run-proof map: every generated equipment is an AHU with its own fan proof)
BOX_ROLES = ("zone_air_temperature", "discharge_air_temperature", "heating_valve_position", "damper_position")


def _proof_map(c: Ctx):
    from open_fdd.run_proof import ProofNode, spec

    wanted = {r for g in spec()["own"].values() for r in g}
    have = {r for r in c.long["role"].unique()}
    return bp.proof_map_from_nodes([ProofNode(e, "s", roles=frozenset(wanted & have), kinds=frozenset({"ahu"})) for e in c.equips])


def _box_prep(c):
    return {"pmap": _proof_map(c)}


@case("box_plot_stats", ["equipment_id", "point_key"], tol=TOL_BOX, prepare=_box_prep)
def _(c, conn, eng, p):
    return _frame(sbp.run_box_stats_sql(conn, eng, roles=BOX_ROLES, proof_map=p["pmap"], site_id=SITE))


@_ref("box_plot_stats")
def _(c, p):
    return bp.box_plot_stats(c.long, roles=BOX_ROLES, proof_map=p["pmap"], site_id=SITE)


@case("box_plot_outliers", ["equipment_id", "point_key", "ts_ms"], tol=TOL_BOX, prepare=_box_prep)
def _(c, conn, eng, p):
    return _frame(sbp.run_box_outliers_sql(conn, eng, roles=BOX_ROLES, proof_map=p["pmap"], site_id=SITE))


@_ref("box_plot_outliers")
def _(c, p):
    return bp.box_plot_outliers(c.long, roles=BOX_ROLES, proof_map=p["pmap"], site_id=SITE)


# ---- BAS vs web outdoor air (BAS = each equipment's outdoor air intake, web = the weather service point)
def _web_key(c):
    """The weather service point (the generator binds it on one equipment); the BAS outdoor air points pair with it."""
    return next(p["point_key"] for p in c.points if p["role"] == "weather_service_air_temperature")


def _bas_prep(c):
    web = c.series(_web_key(c))
    ages = {e: default_web_max_age_seconds(c.series(c.key(e, "outdoor_air_intake_temperature")), web) for e in c.equips}
    return {"web": web, "ages": ages,
            "pairs": [(e, c.key(e, "outdoor_air_intake_temperature"), _web_key(c), int(ages[e] * 1000)) for e in c.equips]}


@case("bas_vs_web_oat", ["equipment_id"], cols=["n", "bias", "mae", "max_abs", "within_band"], tol=TOL_ABS, prepare=_bas_prep)
def _(c, conn, eng, p):
    return _frame(sbw.run_bas_web_sql(conn, eng, p["pairs"], site_id=SITE))


@_ref("bas_vs_web_oat")
def _(c, p):
    return pd.DataFrame([{"equipment_id": e, **bas_vs_web_oat_stats(c.series(c.key(e, "outdoor_air_intake_temperature")), p["web"])}
                         for e in c.equips])


@case("bas_vs_web_points", ["equipment_id", "t"], cols=["bas", "web", "d"], tol=TOL_ABS, prepare=_bas_prep)
def _(c, conn, eng, p):
    return _frame(sbw.run_bas_web_points_sql(conn, eng, p["pairs"], site_id=SITE))


@_ref("bas_vs_web_points")
def _(c, p):
    from open_fdd.analytics.weather_resolver import bas_vs_web_pairs

    parts = []
    for e in c.equips:
        q = bas_vs_web_pairs(c.series(c.key(e, "outdoor_air_intake_temperature")), p["web"], max_age_seconds=p["ages"][e])
        parts.append(q.assign(equipment_id=e, t=_ms(q["t"])))
    return pd.concat(parts, ignore_index=True)


# ---- economizer and mechanical cooling: wide frames of the dataset and the pandas diagnostics
ECON_ROLES = ("supply_fan_operating_status", "supply_fan_command", "outdoor_air_intake_temperature", "return_air_temperature",
              "mixed_air_temperature", "outdoor_air_intake_damper_position_command")


def _econ_prep(c):
    frames, rmap = c.frames(ECON_ROLES)
    roles, points, samples, info = sec.plan_from_frames(frames, rmap)
    return {"frames": frames, "rmap": rmap, "roles": roles, "info": info, "core": (points, samples)}


ECON_COLS = ["equipment_type", "fan_on_hours", "n_fan_on_samples", "n_identifiable", "has_damper", "median_mat_resid_f",
             "mat_resid_mae_f", "dt_min_f"]


@case("economizer_metrics", ["equipment_id"], cols=ECON_COLS, tol=TOL_FRAME, prepare=_econ_prep)
def _(c, conn, eng, p):
    return sec.rows_to_metrics(sec.run_economizer_sql(conn, eng, p["roles"]), p["info"])


@_ref("economizer_metrics")
def _(c, p):
    return economizer_free_cooling_diagnostics(p["frames"], p["rmap"])["metrics"]


@case("economizer_points", ["equipment_id", "t"], cols=["d_or", "d_mr"], tol=TOL_FRAME, prepare=_econ_prep)
def _(c, conn, eng, p):
    return _frame(sec.run_economizer_points_sql(conn, eng, p["roles"]))


@_ref("economizer_points")
def _(c, p):
    pts = economizer_free_cooling_diagnostics(p["frames"], p["rmap"], max_points_per_eq=10 ** 9)["points"]
    pts = pts[pts["oat_f"].notna() & pts["rat_f"].notna()]
    return pd.DataFrame({"equipment_id": pts["equipment_id"].to_numpy(), "t": _ms(pts["timestamp"]),
                         "d_or": pts["delta_or_f"].to_numpy(), "d_mr": pts["delta_mr_f"].to_numpy()})


MECH_ROLES = ("compressor_operating_status", "outdoor_air_intake_temperature")


def _mech_prep(c):
    frames, rmap = c.frames(MECH_ROLES)
    plan, points, samples, types = smc.plan_from_frames(frames, rmap)
    return {"frames": frames, "rmap": rmap, "plan": plan, "types": types, "core": (points, samples)}


@case("mech_cooling_oat_bins", ["equipment_id", "bin_start"], tol=TOL_FRAME, prepare=_mech_prep,
      cols=["hours", "runtime_hours", "valid_elapsed_hours", "coverage_pct", "proof_role", "equipment_type"])
def _(c, conn, eng, p):
    return smc.rows_to_frame(smc.run_mech_bins_sql(conn, eng, p["plan"]), p["types"])


@_ref("mech_cooling_oat_bins")
def _(c, p):
    want = mech_cooling_oat_bins(p["frames"], p["rmap"])
    return want[want["series_kind"] == "individual_device"]


# ---- motor run hours (the dataset core: bound status / command points per equipment)
@case("motor_weekly_runtime", ["equipment_id", "signal", "week_start_ms"], cols=["run_hours", "n_samples", "partial_week"], tol=TOL_ABS)
def _(c, conn, eng, p):
    return _frame(srt.run_runtime_sql(conn, eng, site_id=SITE))


@_ref("motor_weekly_runtime")
def _(c, p):
    return _frame(weekly_motor_hours(c.points, c.samples, site_id=SITE)[0])


@case("motor_weekly_runtime_skipped", ["equipment_id", "family"], cols=["n_points", "reason"])
def _(c, conn, eng, p):
    return pd.DataFrame(srt.run_skipped_sql(conn, eng, site_id=SITE), columns=["equipment_id", "family", "n_points", "reason"])


@_ref("motor_weekly_runtime_skipped")
def _(c, p):
    return pd.DataFrame(weekly_motor_hours(c.points, c.samples, site_id=SITE)[1], columns=["equipment_id", "family", "n_points", "reason"])


# ---- reset scatter: each equipment's discharge air temperature against the web outdoor air temperature
RESET_AGE_S = 600.0


def _reset_prep(c):
    pairs = [(f"{e}-sat", e, c.key(e, "discharge_air_temperature"), _web_key(c), int(RESET_AGE_S * 1000)) for e in c.equips]
    return {"pairs": pairs, "web": c.series(_web_key(c))}


@case("reset_scatter", ["scatter_id", "t"], cols=["x", "y"], tol=TOL_ABS, prepare=_reset_prep)
def _(c, conn, eng, p):
    return _frame(srs.run_reset_scatter_sql(conn, eng, p["pairs"], site_id=SITE))


@_ref("reset_scatter")
def _(c, p):
    parts = []
    for sid, _e, ykey, _x, _a in p["pairs"]:
        q = srs.reset_scatter_pairs(c.series(ykey), p["web"], max_age_seconds=RESET_AGE_S)
        parts.append(q.assign(scatter_id=sid, t=_ms(q["t"])))
    return pd.concat(parts, ignore_index=True)


# ---- zone bands: zone air temperature of every equipment (session tables, not the core)
GRID_STEP = 900_000                     # 15 min
LO_C, HI_C = 20.5555556, 23.888888889


def _zone_prep_band(c):
    rows = c.zone_rows()
    n = len({r[0] for r in rows})
    mz = min(szb.ZONE_BAND_MIN_ZONES, n) or 1
    return {"rows": rows, "min_zones": mz,
            "load": lambda conn, eng: load_relation(conn, eng, "zb_sample", "zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION", rows)}


@case("zone_percentile_band", ["t_ms"], cols=["n", "p10", "p50", "p90"], tol=TOL_ABS, prepare=_zone_prep_band)
def _(c, conn, eng, p):
    return szb.run_zone_band_sql(conn, eng, 300.0, p["min_zones"])


@_ref("zone_percentile_band")
def _(c, p):
    return szb.zone_band_pandas(p["rows"], 300.0, p["min_zones"])


def _zone_prep_fraction(c):
    rows = c.zone_rows()
    grid = list(range(c.t0 - (c.t0 % GRID_STEP) + GRID_STEP, c.t1 + 1, GRID_STEP))

    def load(conn, eng):
        load_relation(conn, eng, "zsf_sample", "zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION", rows)
        load_relation(conn, eng, "zsf_grid", "t_ms BIGINT", [(t,) for t in grid])
    return {"rows": rows, "grid": grid, "n_zones": len({r[0] for r in rows}), "load": load}


@case("zone_satisfied_fraction", ["t_ms"], cols=["n_valid", "n_satisfied", "zone_satisfied_fraction"], tol=TOL_ZONE_FRACTION,
      prepare=_zone_prep_fraction)
def _(c, conn, eng, p):
    out = szf.run_zone_fraction_sql(conn, eng, LO_C, HI_C, n_zones=p["n_zones"])
    out["zone_satisfied_fraction"] = pd.to_numeric(out["zone_satisfied_fraction"], errors="coerce")
    return out


@_ref("zone_satisfied_fraction")
def _(c, p):
    out = szf.zone_satisfied_fraction_pandas(p["rows"], p["grid"], LO_C, HI_C, n_zones=p["n_zones"])
    out["zone_satisfied_fraction"] = pd.to_numeric(out["zone_satisfied_fraction"], errors="coerce")
    return out


# ---------------------------------------------------------------------------------------------------- coverage
def analytics_queries() -> list[str]:
    return sorted(p.stem for p in (ROOT / "sql" / "analytics").glob("*.sql"))


def coverage_problems() -> list[str]:
    """Empty when every ``sql/analytics/*.sql`` is in the leg or listed (with a reason) as not exercised.

    The guard needs the checkout: from an installed wheel there is no ``sql/analytics`` and it returns [] (nothing to check)."""
    if not (ROOT / "sql" / "analytics").is_dir():
        return []
    queries, out = set(analytics_queries()), []
    out += [f"{q}: in neither CASES nor SKIPPED" for q in sorted(queries - set(CASES) - set(SKIPPED))]
    out += [f"{q}: in both CASES and SKIPPED" for q in sorted(set(CASES) & set(SKIPPED))]
    out += [f"{q}: not a sql/analytics query" for q in sorted((set(CASES) | set(SKIPPED)) - queries)]
    out += [f"{q}: SKIPPED without a reason" for q, why in SKIPPED.items() if not why.strip()]
    return out


# ---------------------------------------------------------------------------------------------------- run
def _timed(fn):
    t = time.perf_counter()
    try:
        return fn(), (time.perf_counter() - t) * 1000.0, None
    except Exception as exc:  # noqa: BLE001 - reported per query, the run continues
        return None, (time.perf_counter() - t) * 1000.0, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"


def run_analytics(ds, engines=("duckdb",), *, only: list[str] | None = None, slowest: int = 5) -> dict:
    """Run every case on ``ds`` on each engine; returns the report (``ok`` is False on any mismatch or error)."""
    engines = [e for e in dict.fromkeys(engines)]
    for e in engines:
        if e not in ("duckdb", "postgres", "sqlite", "datafusion"):
            raise ValueError(f"analytics engine {e!r}: choose duckdb, postgres, sqlite or datafusion")
    if "postgres" in engines and not postgres_configured():
        raise RuntimeError("the postgres analytics leg needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
    t_all = time.perf_counter()
    t = time.perf_counter()
    ctx = Ctx(ds)
    prep_ms = (time.perf_counter() - t) * 1000.0
    names = [n for n in CASES if not only or n in only]
    queries: dict[str, dict] = {}
    load_ms: dict[str, float] = {}
    cores: dict[str, Any] = {}
    for eng in engines:                 # the shared dataset core, loaded once per engine
        t = time.perf_counter()
        cm = database(eng, ctx.points, ctx.samples)
        cores[eng] = (cm, cm.__enter__())
        load_ms[eng] = round((time.perf_counter() - t) * 1000.0, 1)
    try:
        for name in names:
            cs = CASES[name]
            q = queries[name] = {"engines": {}}
            prep, prep_t, err = _timed(lambda: (cs.prepare(ctx) if cs.prepare else {}))
            if err:
                q["error"] = f"prepare: {err}"
                q["verdict"] = "error"
                continue
            want, pandas_ms, err = _timed(lambda: _frame(cs.ref(ctx, prep)))
            q["pandas_ms"] = round(pandas_ms + prep_t, 1)
            if err:
                q["error"] = f"pandas: {err}"
                q["verdict"] = "error"
                continue
            q["pandas_rows"] = len(want)
            for eng in engines:
                own = prep.get("core")

                def work():
                    if own is not None:
                        with database(eng, *own) as conn:
                            return _timed_run(cs, ctx, conn, eng, prep)
                    if "load" in prep:
                        with database(eng) as conn:
                            prep["load"](conn, eng)
                            return _timed_run(cs, ctx, conn, eng, prep)
                    return _timed_run(cs, ctx, cores[eng][1], eng, prep)

                res, _wall, err = _timed(work)
                e = q["engines"][eng] = {}
                if err:
                    e.update(verdict="error", detail=[err.splitlines()[0]], error=err)
                    continue
                got, sql_ms = res
                diff = compare_frames(got, want, cs.key, cs.cols, cs.tol)
                e.update(verdict="mismatch" if diff else "match", sql_ms=round(sql_ms, 1), rows=len(got), detail=diff[:5])
            verdicts = {e["verdict"] for e in q["engines"].values()}
            q["verdict"] = "match" if verdicts == {"match"} else ("mismatch" if "mismatch" in verdicts else "error")
            if q["pandas_rows"] == 0 and q["verdict"] == "match":
                q["empty"] = True       # both sides returned no rows: equal, but nothing was compared
    finally:
        for cm, _conn in cores.values():
            cm.__exit__(None, None, None)
    for n in SKIPPED:
        queries[n] = {"verdict": "skipped", "reason": SKIPPED[n]}
    timings = sorted(((n, eng, e["sql_ms"]) for n, q in queries.items() for eng, e in q.get("engines", {}).items() if "sql_ms" in e),
                     key=lambda r: -r[2])
    counts = {v: sum(1 for q in queries.values() if q["verdict"] == v) for v in ("match", "mismatch", "error", "skipped")}
    return {"engines": engines, "queries": queries, "counts": counts, "ok": not (counts["mismatch"] or counts["error"]),
            "empty": sorted(n for n, q in queries.items() if q.get("empty")),
            "slowest": [{"query": n, "engine": e, "sql_ms": ms} for n, e, ms in timings[:slowest]],
            "core_load_ms": load_ms, "prepare_ms": round(prep_ms, 1), "wall_s": round(time.perf_counter() - t_all, 2),
            "rows": len(ctx.long)}


def _timed_run(cs, ctx, conn, eng, prep):
    t = time.perf_counter()
    got = _frame(cs.run(ctx, conn, eng, prep))
    return got, (time.perf_counter() - t) * 1000.0


def table(rep: dict) -> str:
    """The per-query verdict and time table (markdown, also the job summary)."""
    engs = rep["engines"]
    head = "| query | pandas rows | pandas ms | " + " | ".join(f"{e} verdict | {e} ms" for e in engs) + " |"
    lines = [head, "|" + "---|" * (3 + 2 * len(engs))]
    for name, q in sorted(rep["queries"].items()):
        if q.get("verdict") == "skipped":
            lines.append(f"| {name} | skipped: {q['reason']} | | " + " | ".join("| " for _ in engs) + "|")
            continue
        cells = []
        for e in engs:
            r = q.get("engines", {}).get(e, {})
            v = r.get("verdict", q.get("verdict", "error"))
            cells += [v.upper() + (" (0 rows)" if q.get("empty") and v == "match" else ""), str(r.get("sql_ms", ""))]
        lines.append(f"| {name} | {q.get('pandas_rows', '')} | {q.get('pandas_ms', '')} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def summary(rep: dict) -> str:
    c = rep["counts"]
    out = [f"### Analytics pandas == SQL ({rep['rows']} samples, engines {', '.join(rep['engines'])})", "",
           f"match {c['match']}, mismatch {c['mismatch']}, error {c['error']}, skipped {c['skipped']}; "
           f"core load ms {rep['core_load_ms']}; wall {rep['wall_s']} s", "", table(rep), "",
           "Slowest SQL: " + ", ".join(f"{s['query']} on {s['engine']} {s['sql_ms']} ms" for s in rep["slowest"])]
    if rep["empty"]:
        out.append(f"\nBoth sides empty (nothing compared): {', '.join(rep['empty'])}")
    for n, q in sorted(rep["queries"].items()):
        for eng, e in q.get("engines", {}).items():
            if e["verdict"] != "match":
                out.append(f"\n{n} on {eng}: {e['verdict']} " + "; ".join(e.get("detail", [])))
        if q.get("error"):
            out.append(f"\n{n}: {q['error'].splitlines()[0]}")
    return "\n".join(out)
