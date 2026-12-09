"""Helpers for the analytics parity notebook: each analytics query, its SQL output and its pandas twin on one dataset.

The data are the synthetic SI builders the CI parity tests use (``tests/test_sql_*.py``), loaded by path, so the
notebook shows exactly what CI proves. ``show_analytic(name)`` runs both sides, prints MATCH or MISMATCH and plots.
"""
from __future__ import annotations

import importlib.util
import math
import sqlite3
import sys
from pathlib import Path

import matplotlib

if "ipykernel" not in sys.modules:   # in a notebook the inline backend draws the figure
    matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "tests", Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import nbstyle as st_  # noqa: E402  one look for both notebooks

from open_fdd.analytics.sql_anomaly import create_core, load_core  # noqa: E402

_MODS: dict = {}


def tmod(name: str):
    """A CI test module loaded by path (its builders make the synthetic data)."""
    if name not in _MODS:
        spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / f"{name}.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _MODS[name] = m
    return _MODS[name]


def core_conn(points, samples, engine="duckdb"):
    import duckdb

    conn = duckdb.connect(":memory:") if engine == "duckdb" else sqlite3.connect(":memory:")
    create_core(conn, engine)
    load_core(conn, engine, points, samples)
    return conn


def long_to_core(long):
    pts = long.drop_duplicates("point_key")
    points = [{"site_id": "local", "point_key": r.point_key, "equipment_id": r.equipment_id, "role": r.role} for r in pts.itertuples()]
    samples = [("local", r.point_key, int(r.ts_ms), None if pd.isna(r.value) else float(r.value)) for r in long.itertuples()]
    return points, samples


def _ms(index):
    return (pd.DatetimeIndex(index).tz_convert("UTC").as_unit("ns").asi8 // 1_000_000).astype("int64")


def _df(x):
    return x if isinstance(x, pd.DataFrame) else pd.DataFrame(x)


# ---- cases: each returns dict(sql=DataFrame, pandas=DataFrame, key=[...], plot=dict(...), note=str) ----------------

def c_sensor_stats():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    long = tmod("test_sql_point_stats")._long()
    conn = core_conn(*long_to_core(long), "sqlite")
    return dict(sql=_df(sps.run_sensor_stats_sql(conn, "sqlite")), pandas=ps.sensor_stats(long), key=["point_key"],
                plot=dict(kind="bar", x="point_key", y="avg_val", ylabel="mean value (SI of the point)"))


def c_diurnal_hourly():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    long = tmod("test_sql_point_stats")._long()
    conn = core_conn(*long_to_core(long), "sqlite")
    return dict(sql=_df(sps.run_diurnal_sql(conn, "sqlite")), pandas=ps.diurnal_hourly(long), key=["point_key", "hour_utc"],
                plot=dict(kind="line", x="hour_utc", y="avg_val", by="point_key", ngroups=3, ylabel="hourly mean (SI of the point)"))


def c_setpoints_latest():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    long = tmod("test_sql_point_stats")._long()
    conn = core_conn(*long_to_core(long), "sqlite")
    return dict(sql=_df(sps.run_setpoints_sql(conn, "sqlite")),
                pandas=ps.latest_setpoints(long, sps.default_setpoint_roles()), key=["point_key"],
                plot=dict(kind="bar", x="point_key", y="value", ylabel="latest setpoint value"))


def _slice2():
    t = tmod("test_sql_point_stats")
    long = t._long2()
    conn = core_conn(*long_to_core(long), "sqlite")
    t._load2  # noqa: B018 (the bound-but-empty OAT point is part of the pandas twin's point list)
    conn.execute("INSERT INTO fdd.point VALUES ('local', 'a/oat', 'AHU-1', 'outdoor_air_intake_temperature')")
    return t, long, conn


def c_role_timeseries():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    _, long, conn = _slice2()
    roles = ["zone_air_temperature", "discharge_air_temperature", "discharge_air_static_pressure"]
    return dict(sql=_df(sps.run_role_timeseries_sql(conn, "sqlite", roles, limit=77)),
                pandas=ps.role_timeseries(long, roles, limit=77), key=["point_key", "t"],
                plot=dict(kind="line", x="t", y="value", by="point_key", ngroups=3, ylabel="value (SI of the point)", xtime=True))


def c_anomaly_series_coverage():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    t, long, conn = _slice2()
    return dict(sql=_df(sps.run_anomaly_coverage_sql(conn, "sqlite")), pandas=ps.anomaly_coverage(t._points2(long), long),
                key=["point_key"], plot=dict(kind="bar", x="point_key", y="n", ylabel="samples in window"))


def c_pid_hunting_proxy():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    _, long, conn = _slice2()
    return dict(sql=_df(sps.run_pid_hunting_sql(conn, "sqlite")), pandas=ps.pid_hunting_proxy(long), key=["point_key"],
                plot=dict(kind="bar", x="point_key", y="var_val", ylabel="variance (SI^2 of the point)"))


def c_meter_daily():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    long = tmod("test_sql_point_stats")._long3()
    conn = core_conn(*long_to_core(long), "sqlite")
    return dict(sql=_df(sps.run_meter_daily_sql(conn, "sqlite")), pandas=ps.meter_daily(long), key=["point_key", "day_ms"],
                plot=dict(kind="line", x="day_ms", y="avg_val", by="point_key", ngroups=3, ylabel="daily mean (SI of the point)", xtime=True))


def c_mv_change_point_daily():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    long = tmod("test_sql_point_stats")._long3()
    conn = core_conn(*long_to_core(long), "sqlite")
    return dict(sql=_df(sps.run_mv_change_point_sql(conn, "sqlite")), pandas=ps.mv_change_points(long), key=["point_key", "day_ms"],
                plot=dict(kind="scatter", x="day_ms", y="delta_avg", by="point_key", ngroups=3, ylabel="day-over-day change of the daily mean", xtime=True))


def c_zone_comfort():
    from open_fdd.analytics import point_stats as ps, sql_point_stats as sps

    t = tmod("test_sql_point_stats")
    long = t._long4()
    conn = core_conn(*long_to_core(long), "sqlite")
    return dict(sql=_df(sps.run_zone_comfort_sql(conn, "sqlite", t.OCC, lo_c=21.0, hi_c=24.0)),
                pandas=ps.zone_comfort(long, t.OCC, lo_c=21.0, hi_c=24.0), key=["point_key"],
                plot=dict(kind="bar", x="point_key", y="pct_in_band", ylabel="occupied time in 21-24 degC band [%]"))


def c_anomaly_zscore():
    from open_fdd.analytics.anomaly.detectors import rolling_zscore_flags
    from open_fdd.analytics.sql_anomaly import run_zscore_sql
    from open_fdd.parity import generate

    ds = generate(0, 2, 3, "basic")
    points, samples = ds.to_core_rows()
    points = [{**p, "site_id": "parity"} for p in points]
    conn = core_conn(points, samples, "sqlite")
    rows = run_zscore_sql(conn, "sqlite", window=12, threshold=3.0, site_id="parity")
    sql = pd.DataFrame([{"point_key": r["point_key"], "ts_ms": int(r["ts"])} for r in rows if r["is_anomaly"]])
    by: dict = {}
    for _s, key, ts, v in samples:
        by.setdefault(key, []).append((ts, v))
    out = []
    for key, rr in by.items():
        rr.sort()
        s = pd.Series([v for _, v in rr], index=[t for t, _ in rr], dtype=float)
        f = rolling_zscore_flags(s, window=12, threshold=3.0)
        out += [{"point_key": key, "ts_ms": int(t)} for t in f.index[f.to_numpy()]]
    pan = pd.DataFrame(out)
    # plot the series with the most flags, flags marked by each engine
    top = sql.groupby("point_key").size().idxmax() if len(sql) else samples[0][1]
    ser = pd.DataFrame([(ts, v) for _s, k, ts, v in samples if k == top], columns=["ts_ms", "value"]).sort_values("ts_ms")
    return dict(sql=sql, pandas=pan, key=["point_key", "ts_ms"],
                plot=dict(kind="flags", series=ser, top=top, sql=sql[sql.point_key == top], pan=pan[pan.point_key == top]),
                note=f"rolling window 12 samples, threshold 3.0 sigma; {len(sql)} flagged samples over {len(by)} points.")


def _boxdata():
    from open_fdd.analytics import box_plot as bp, sql_box_plot as sbp

    t = tmod("test_sql_box_plot")
    long = t._data()
    conn = core_conn(*long_to_core(long), "sqlite")
    pm = bp.proof_map_from_nodes(t._nodes())
    return t, long, conn, pm, bp, sbp


def c_box_plot_stats():
    t, long, conn, pm, bp, sbp = _boxdata()
    return dict(sql=_df(sbp.run_box_stats_sql(conn, "sqlite", roles=t.ROLES, proof_map=pm)),
                pandas=bp.box_plot_stats(long, roles=t.ROLES, proof_map=pm), key=["equipment_id", "point_key"],
                plot=dict(kind="bar", x="equipment_id", y="median", ylabel="median (SI of the point)"),
                note="Samples are kept only while the feeding AHU's fan runs (run proof).")


def c_box_plot_outliers():
    t, long, conn, pm, bp, sbp = _boxdata()
    return dict(sql=_df(sbp.run_box_outliers_sql(conn, "sqlite", roles=t.ROLES, proof_map=pm)),
                pandas=bp.box_plot_outliers(long, roles=t.ROLES, proof_map=pm), key=["equipment_id", "point_key", "ts_ms"],
                plot=dict(kind="scatter", x="ts_ms", y="value", by="equipment_id", ngroups=3, ylabel="outlier value (SI of the point)", xtime=True))


def _basweb():
    from open_fdd.analytics.weather_resolver import default_web_max_age_seconds

    t = tmod("test_sql_bas_web")
    web, bas = t._series()
    points, samples = t._core(web, bas)
    pairs = [(eq, f"{eq}/oat", "web", int(default_web_max_age_seconds(s, web) * 1000)) for eq, s in bas.items()]
    return web, bas, core_conn(points, samples, "sqlite"), pairs


def c_bas_vs_web_oat():
    from open_fdd.analytics.sql_bas_web import run_bas_web_sql
    from open_fdd.analytics.weather_resolver import bas_vs_web_oat_stats

    web, bas, conn, pairs = _basweb()
    sql = _df(run_bas_web_sql(conn, "sqlite", pairs))
    pan = pd.DataFrame([{"equipment_id": eq, **bas_vs_web_oat_stats(s, web)} for eq, s in bas.items()])
    return dict(sql=sql, pandas=pan, key=["equipment_id"], cols=["n", "bias", "mae", "max_abs", "within_band"],
                plot=dict(kind="bar", x="equipment_id", y="mae", ylabel="mean absolute error vs web OAT [K]"))


def c_bas_vs_web_points():
    from open_fdd.analytics.sql_bas_web import run_bas_web_points_sql
    from open_fdd.analytics.weather_resolver import bas_vs_web_pairs

    web, bas, conn, pairs = _basweb()
    sql = _df(run_bas_web_points_sql(conn, "sqlite", pairs))
    pan = pd.concat([bas_vs_web_pairs(s, web).assign(equipment_id=eq) for eq, s in bas.items()], ignore_index=True)
    pan["t"] = _ms(pan["t"]) if not pd.api.types.is_integer_dtype(pan["t"]) else pan["t"]
    return dict(sql=sql, pandas=pan, key=["equipment_id", "t"], cols=["bas", "web", "d"],
                plot=dict(kind="scatter", x="web", y="bas", by="equipment_id", ngroups=2, ylabel="BAS outdoor air temperature [degC]",
                          xlabel="web outdoor air temperature [degC]"))


def c_economizer_metrics():
    from open_fdd.analytics.core import economizer_free_cooling_diagnostics
    from open_fdd.analytics.sql_economizer import economizer_metrics_sql

    t = tmod("test_sql_economizer")
    frames, rm = t._frames()
    want = economizer_free_cooling_diagnostics(frames, rm)["metrics"]
    return dict(sql=economizer_metrics_sql(frames, rm, engine="duckdb"), pandas=want, key=["equipment_id"], cols=t.COLS[1:],
                plot=dict(kind="bar", x="equipment_id", y="fan_on_hours", ylabel="fan on [h]"))


def c_economizer_points():
    from open_fdd.analytics.core import economizer_free_cooling_diagnostics
    from open_fdd.analytics.sql_economizer import plan_from_frames, run_economizer_points_sql

    t = tmod("test_sql_economizer")
    frames, rm = t._frames()
    roles, points, samples, _info = plan_from_frames(frames, rm)
    conn = core_conn(points, samples, "duckdb")
    sql = _df(run_economizer_points_sql(conn, "duckdb", roles))
    pts = economizer_free_cooling_diagnostics(frames, rm, max_points_per_eq=10 ** 9)["points"]
    pts = pts[pts["oat_f"].notna() & pts["rat_f"].notna()]
    pan = pd.DataFrame({"equipment_id": pts["equipment_id"].to_numpy(), "t": _ms(pts["timestamp"]),
                        "d_or": pts["delta_or_f"].to_numpy(), "d_mr": pts["delta_mr_f"].to_numpy()})
    return dict(sql=sql, pandas=pan, key=["equipment_id", "t"], cols=["d_or", "d_mr"],
                note="Column names ending in _f are legacy API names; the values are SI (K).",
                plot=dict(kind="scatter", x="d_or", y="d_mr", by="equipment_id", ngroups=3, ylabel="mixed - return air temperature [K]",
                          xlabel="outdoor - return air temperature [K]"))


def c_mech_cooling_oat_bins():
    from open_fdd.analytics.core import mech_cooling_oat_bins
    from open_fdd.analytics.sql_mech_cooling import mech_cooling_oat_bins_sql

    t = tmod("test_sql_mech_cooling")
    frames, rm = t._frames()
    want = mech_cooling_oat_bins(frames, rm)
    want = want[want["series_kind"] == "individual_device"]
    return dict(sql=mech_cooling_oat_bins_sql(frames, rm, engine="duckdb"), pandas=want, key=["equipment_id", "bin_start"],
                cols=["hours", "runtime_hours", "valid_elapsed_hours", "coverage_pct"],
                plot=dict(kind="line", x="bin_start", y="runtime_hours", by="equipment_id", ngroups=3,
                          ylabel="compressor run time per outdoor-air bin [h]", xlabel="outdoor air bin start [degC]"))


def c_motor_weekly_runtime():
    from open_fdd.analytics.sql_runtime import motor_run_hours_weekly_sql

    t = tmod("test_sql_motor_runtime")
    frames, rm = t._frames()
    want = t._pandas_reference(frames, rm)
    return dict(sql=motor_run_hours_weekly_sql(frames, rm, engine="duckdb"), pandas=want, key=["equipment_id", "signal", "week_start"],
                cols=["hours", "avg_oat_c", "partial_week"],
                plot=dict(kind="bar", x="week_label", y="hours", by="signal", ngroups=3, ylabel="motor run time per week [h]"))


def _motor_model():
    t = tmod("test_motor_families_runtime")
    return t._model()


def c_motor_weekly_runtime_skipped():
    from open_fdd.analytics.motor_runtime import weekly_motor_hours
    from open_fdd.analytics.sql_runtime import run_skipped_sql, run_runtime_sql

    points, samples = _motor_model()
    conn = core_conn(points, samples, "duckdb")
    rows, skipped = run_runtime_sql(conn, "duckdb"), run_skipped_sql(conn, "duckdb")
    want, want_skipped = weekly_motor_hours(points, samples)
    return dict(sql=_df(skipped), pandas=_df(want_skipped), key=["equipment_id", "family"], plot=dict(kind="table"),
                extra=dict(sql=_df(rows), pandas=_df(want), key=["equipment_id", "signal", "week_start_ms"],
                           cols=["run_hours", "n_samples", "partial_week"], label="weekly run hours of the same model"),
                note="The skipped list names families bound to more than one point (ambiguous binding); they are not summed.")


def c_reset_scatter():
    from open_fdd.analytics import sql_reset_scatter as rs

    t = tmod("test_sql_reset_scatter")
    web, ys = t._series()
    points, samples = t._core(web, ys)
    conn = core_conn(points, samples, "duckdb")
    sql = _df(rs.run_reset_scatter_sql(conn, "duckdb", t.PAIRS))
    parts = []
    for sid, name in (("ahu-discharge_air_temperature", "discharge_air_temperature"), ("blr-hws", "hws")):
        p = rs.reset_scatter_pairs(ys[name], web, max_age_seconds=5400)
        parts.append(p.assign(scatter_id=sid, t=_ms(p["t"])))
    return dict(sql=sql, pandas=pd.concat(parts, ignore_index=True), key=["scatter_id", "t"], cols=["x", "y"],
                plot=dict(kind="scatter", x="x", y="y", by="scatter_id", ngroups=2, ylabel="supply temperature [degC]",
                          xlabel="outdoor air temperature [degC]"))


def _zone_samples(zones=12, minutes=180, seed=7):
    rng = np.random.default_rng(seed)
    t0 = 1_767_225_600_000
    rows = []
    for z in range(zones):
        base = 21.0 + 0.4 * z - 2.0
        for m in range(0, minutes, 1 + z % 3):
            rows.append((f"z{z}", t0 + m * 60_000, round(float(base + 1.5 * math.sin(m / 40.0) + rng.normal(0, 0.2)), 3)))
    return rows, t0


def c_zone_percentile_band():
    from open_fdd.analytics.sql_zone_band import zone_band_pandas, zone_band_sql

    rows, t0 = _zone_samples()
    return dict(sql=zone_band_sql(rows, 300.0, 5, engine="duckdb"), pandas=zone_band_pandas(rows, 300.0, 5), key=["t_ms"],
                plot=dict(kind="band", x="t_ms", ys=["p10", "p50", "p90"], ylabel="zone air temperature [degC]"))


def c_zone_satisfied_fraction():
    from open_fdd.analytics.sql_zone_fraction import zone_satisfied_fraction_pandas, zone_satisfied_fraction_sql

    rows, t0 = _zone_samples()
    grid = [t0 + m * 300_000 for m in range(0, 36)]
    lo, hi = 20.5555556, 23.888888889
    sql = zone_satisfied_fraction_sql(rows, grid, lo, hi, 3600.0, engine="duckdb", n_zones=12)
    pan = zone_satisfied_fraction_pandas(rows, grid, lo, hi, 3600.0, n_zones=12)
    for d in (sql, pan):
        d["zone_satisfied_fraction"] = pd.to_numeric(d["zone_satisfied_fraction"], errors="coerce")
    return dict(sql=sql, pandas=pan, key=["t_ms"], cols=["n_valid", "n_satisfied", "zone_satisfied_fraction"],
                plot=dict(kind="line", x="t_ms", y="zone_satisfied_fraction", ylabel="zones inside 20.6-23.9 degC [0-1]"))


CASES = {n[2:]: f for n, f in list(globals().items()) if n.startswith("c_") and callable(f)}


# ---- compare and draw --------------------------------------------------------------------------------------------
def _norm(df, key, cols=None):
    df = df.copy()
    for k in key:
        if k not in df.columns:
            raise KeyError(k)
    df = df.sort_values(key, kind="stable").reset_index(drop=True)
    return df


def compare_frames(sql, pan, key, cols=None):
    """(ok, message): same rows (by key) and the same values (1e-6 relative / 1e-6 absolute) in the shared columns."""
    sql, pan = _norm(sql, key), _norm(pan, key)
    if len(sql) != len(pan):
        return False, f"row counts differ: SQL {len(sql)} vs pandas {len(pan)}"
    cols = cols if cols is not None else [c for c in sql.columns if c in pan.columns and c not in key]
    if not cols:
        return True, f"{len(sql)} rows, identical keys"
    for k in key:
        if list(map(str, sql[k])) != list(map(str, pan[k])):
            return False, f"key column {k} differs"
    bad = []
    for c in cols:
        a, b = sql[c], pan[c]
        for x, y in zip(a, b):
            xn, yn = x is None or (isinstance(x, float) and math.isnan(x)) or x is pd.NA, y is None or (isinstance(y, float) and math.isnan(y)) or y is pd.NA
            if xn or yn:
                if xn != yn:
                    bad.append(c)
                    break
                continue
            try:
                if not math.isclose(float(x), float(y), rel_tol=1e-6, abs_tol=1e-6):
                    bad.append(c)
                    break
            except (TypeError, ValueError):
                if str(x) != str(y):
                    bad.append(c)
                    break
    if bad:
        return False, f"values differ in columns {bad}"
    return True, f"{len(sql)} rows x {len(cols)} columns compared"


def _x(df, spec):
    x = df[spec["x"]]
    if spec.get("xtime"):
        return pd.to_datetime(x, unit="ms", utc=True)
    return x


def _draw(case):
    spec, sql, pan = case["plot"], case["sql"], case["pandas"]
    kind = spec["kind"]
    if kind == "table":
        return None
    fig, ax = plt.subplots(figsize=(10, 3.6))
    if kind == "bar":
        s, p = sql.reset_index(drop=True), pan.reset_index(drop=True)
        if "by" in spec:
            keys = [spec["x"], spec["by"]]
            s = s.assign(_k=s[keys[0]].astype(str) + " " + s[keys[1]].astype(str)).groupby("_k")[spec["y"]].sum()
            p = p.assign(_k=p[keys[0]].astype(str) + " " + p[keys[1]].astype(str)).groupby("_k")[spec["y"]].sum()
            sx, px = s.index.tolist(), p.index.tolist()
            s, p = s.reset_index(drop=True), p.reset_index(drop=True)
        else:
            sx, px = s[spec["x"]].astype(str).tolist(), p[spec["x"]].astype(str).tolist()
        labels = list(dict.fromkeys(sx + px))
        sv = dict(zip(sx, s[spec["y"]] if not isinstance(s, pd.Series) else s.tolist()))
        pv = dict(zip(px, p[spec["y"]] if not isinstance(p, pd.Series) else p.tolist()))
        i = np.arange(len(labels))
        ax.bar(i - 0.2, [pd.to_numeric(pd.Series([sv.get(l)]), errors="coerce").iloc[0] for l in labels], 0.4, color=st_.SQL, label="SQL")
        ax.bar(i + 0.2, [pd.to_numeric(pd.Series([pv.get(l)]), errors="coerce").iloc[0] for l in labels], 0.4, color=st_.PANDAS, label="pandas")
        ax.set_xticks(i)
        ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=7)
    elif kind in ("line", "scatter"):
        groups = (sql.groupby(spec["by"]).size().sort_values(ascending=False).index[: spec.get("ngroups", 3)] if "by" in spec else [None])
        for g in groups:
            sg = sql if g is None else sql[sql[spec["by"]] == g]
            pg = pan if g is None else pan[pan[spec["by"]] == g]
            sg, pg = sg.sort_values(spec["x"]), pg.sort_values(spec["x"])
            lab = "" if g is None else f" {g}"
            if kind == "line":
                ax.plot(_x(sg, spec), sg[spec["y"]], "-", color=st_.SQL, lw=2, alpha=0.6, label="SQL" + lab)
                ax.plot(_x(pg, spec), pg[spec["y"]], ":", lw=1.2, color=st_.PANDAS, label="pandas" + lab)
            else:
                ax.scatter(_x(sg, spec), sg[spec["y"]], s=18, marker="o", alpha=0.5, label="SQL" + lab)
                ax.scatter(_x(pg, spec), pg[spec["y"]], s=8, marker="x", color=st_.PANDAS, linewidths=0.8, label="pandas" + lab)
    elif kind == "band":
        t = pd.to_datetime(sql[spec["x"]], unit="ms", utc=True)
        tp = pd.to_datetime(pan[spec["x"]], unit="ms", utc=True)
        ax.fill_between(t, sql["p10"].astype(float), sql["p90"].astype(float), color=st_.SQL, alpha=0.25, label="SQL p10-p90")
        ax.plot(t, sql["p50"].astype(float), color=st_.SQL, lw=2, alpha=0.7, label="SQL p50")
        ax.plot(tp, pan["p10"].astype(float), ":", color=st_.PANDAS, lw=1.2, label="pandas p10 / p50 / p90")
        ax.plot(tp, pan["p50"].astype(float), ":", color=st_.PANDAS, lw=1.2)
        ax.plot(tp, pan["p90"].astype(float), ":", color=st_.PANDAS, lw=1.2)
    elif kind == "flags":
        s = spec["series"]
        t = pd.to_datetime(s["ts_ms"], unit="ms", utc=True)
        ax.plot(t, s["value"], color="grey", lw=0.8, label=spec["top"])
        for d, name, m, c in ((spec["sql"], "SQL flag", "o", st_.SQL), (spec["pan"], "pandas flag", "x", st_.PANDAS)):
            if len(d):
                ss = s[s["ts_ms"].isin(d["ts_ms"])]
                ax.scatter(pd.to_datetime(ss["ts_ms"], unit="ms", utc=True), ss["value"], marker=m, color=c, s=30 if m == "o" else 14, label=name, alpha=0.6)
    ax.set_ylabel(spec.get("ylabel", ""))
    if spec.get("xlabel"):
        ax.set_xlabel(spec["xlabel"])
    ax.set_title(case["name"].replace("_", " ").capitalize())
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    return fig


_CACHE: dict = {}


def setup():
    """Set the figure style shared with the fault notebook and clear the case cache."""
    st_.apply_style()
    _CACHE.clear()


def _case(name):
    if name not in _CACHE:
        case = CASES[name]()
        case["name"] = name
        ok, msg = compare_frames(case["sql"], case["pandas"], case["key"], case.get("cols"))
        ex = case.get("extra")
        ex_res = compare_frames(ex["sql"], ex["pandas"], ex["key"], ex.get("cols")) if ex else None
        case["_res"] = (ok, msg, ex_res)
        _CACHE[name] = case
    return _CACHE[name]


def _ok(case):
    ok, _, ex = case["_res"]
    return ok and (ex[0] if ex else True)


def scoreboard(names, coverage):
    """Styled table of every query (rows each side, verdict), and the MATCH count."""
    from IPython.display import display

    rows = []
    for n in names:
        c = _case(n)
        rows.append({"Query": n, "Test in CI": coverage[n]["test"], "SQL rows": len(c["sql"]), "pandas rows": len(c["pandas"]),
                     "Verdict": "MATCH" if _ok(c) else "MISMATCH"})
    df = pd.DataFrame(rows)
    print(f"MATCH: {int((df['Verdict'] == 'MATCH').sum())}   MISMATCH: {int((df['Verdict'] == 'MISMATCH').sum())}   (total {len(df)} queries)")
    display(st_.base_style(df).map(st_.verdict_css, subset=["Verdict"]))


def show_analytic(name: str):
    """Run one analytics query on both sides, show the verdict, draw (or tabulate) the two outputs."""
    from IPython.display import HTML, display

    case = _case(name)
    ok, msg, ex = case["_res"]
    v = "MATCH" if ok else "MISMATCH"
    bg, fg = st_.VERDICT_COLOURS[v]
    display(HTML(f"<span style='background:{bg};color:{fg};font-weight:600;padding:2px 9px;border-radius:10px;font-size:12px'>{v}</span> "
                 f"&nbsp;<span style='color:{st_.MUTED}'>{msg}</span>"))
    if case.get("note"):
        print(case["note"])
    if ex:
        print(f"{case['extra']['label']}: {'MATCH' if ex[0] else 'MISMATCH'} - {ex[1]}")
    fig = _draw(case)
    if fig is not None:
        plt.show()
    else:
        print("SQL output (first 12 rows):")
        display(st_.base_style(case["sql"].head(12)))
        print("pandas output (first 12 rows):")
        display(st_.base_style(case["pandas"].head(12)))
    return _ok(case)


def stress_verdict(equips: int = 2, days: int = 2):
    """Run the nightly analytics stress leg (tests/parity/analytics_leg.py) at a small size on DuckDB and show the table."""
    from IPython.display import display

    sys.path.insert(0, str(ROOT / "tests" / "parity"))
    import analytics_leg as al
    from open_fdd.parity import generate

    rep = al.run_analytics(generate(0, equips, days, "basic"), ["duckdb"])
    rows = [{"Query": n, "pandas rows": q.get("pandas_rows"), "pandas ms": q.get("pandas_ms"),
             "SQL ms": q["engines"]["duckdb"].get("sql_ms") if q.get("engines") else None,
             "Verdict": "MATCH" if q["verdict"] == "match" else q["verdict"].upper()} for n, q in sorted(rep["queries"].items())]
    c = rep["counts"]
    print(f"{equips} equipment x {days} days, {rep['rows']} samples: MATCH {c['match']}, MISMATCH {c['mismatch']}, "
          f"error {c['error']}, skipped {c['skipped']}")
    display(st_.base_style(pd.DataFrame(rows)).map(st_.verdict_css, subset=["Verdict"]))
    return rep["ok"]
