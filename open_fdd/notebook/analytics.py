"""The SQL analytics of the charts against their pandas twins, on the same generated dataset.

``analytics("zone_satisfied_fraction")`` gives the query text, the pandas twin and ``.compare(data)``: both sides run on
``dataset(...)`` through the cases of the stress leg (``open_fdd.parity.analytics_leg``, the code the nightly run uses), and the
two answers are compared with the leg's tolerance. ``analytics_stress`` runs the leg itself for a verdict and a time per query.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import re
import textwrap

import numpy as np
import pandas as pd

from open_fdd.notebook import _data, style as st_
from open_fdd.notebook.data import Data, current
from open_fdd.notebook.rules import Source

#: Textbook analytics pilots: notebook ``pandas_source`` shows these real helpers (not the full twin).
TEXTBOOK_ANALYTICS_PANDAS: dict[str, tuple[str, tuple[str, ...]]] = {
    "motor_weekly_runtime": (
        "open_fdd.analytics.motor_runtime",
        ("_motor_value_normalized", "_motor_interval_on", "weekly_totals_from_sorted_samples"),
    ),
    "mech_cooling_oat_bins": (
        "open_fdd.analytics.core",
        ("_mech_mask_durations", "_mech_oat_run_seconds_si", "_seconds_in_oat_bins_si"),
    ),
    "zone_satisfied_fraction": (
        "open_fdd.analytics.sql_zone_fraction",
        ("min_valid_zones", "_zone_valid_satisfied_counts", "_zone_satisfied_fraction_values"),
    ),
}

ANALYTICS_NOTEBOOK_INLINE: frozenset[str] = frozenset(
    {"economizer_metrics", "economizer_points", "motor_weekly_runtime_skipped"}
)


class AnalyticsInlineSourceError(ValueError):
    """Notebook inline pandas excerpt could not be derived from analytics source."""


def _require_substrings(text: str, needles: tuple[str, ...], *, label: str) -> None:
    missing = [n for n in needles if n not in text]
    if missing:
        raise AnalyticsInlineSourceError(f"{label}: expected source fragments missing: {missing!r}")


def _slice_function_source(func_src: str, start: str, end: str | None, *, label: str) -> str:
    if start not in func_src:
        raise AnalyticsInlineSourceError(f"{label}: start marker {start!r} not in {func_src.splitlines()[0]!r}…")
    # Keep the first line's indentation so dedent treats every line equally.
    line_start = func_src.rfind("\n", 0, func_src.index(start)) + 1
    chunk = func_src[line_start:]
    if end is not None:
        j = chunk.find(end, len(start))
        if j == -1:
            raise AnalyticsInlineSourceError(f"{label}: end marker {end!r} not found after {start!r}")
        chunk = chunk[:j]
    return textwrap.dedent(chunk).rstrip()


def _economizer_diagnostics_source() -> str:
    from open_fdd.analytics.core import economizer_free_cooling_diagnostics

    return inspect.getsource(economizer_free_cooling_diagnostics)


def _economizer_points_inline(func_src: str) -> str:
    damper = _slice_function_source(
        func_src,
        "damper_fb = None",
        "if oat is None",
        label="economizer_points damper",
    )
    points = _slice_function_source(
        func_src,
        'delta_or = sub["delta_or_f"]',
        "# Downsample for Plotly",
        label="economizer_points calc",
    )
    block = f"{damper}\n\n{points}"
    _require_substrings(
        block,
        (
            "outdoor_air_intake_damper_position_command",
            "if damper_fb is not None",
            "oa_frac_temp_pct",
            ".clip(-20,",
            "mat_resid_f",
        ),
        label="economizer_points",
    )
    return block


def _economizer_metrics_inline(func_src: str) -> str:
    fit = _slice_function_source(
        func_src,
        'g = sub.loc[ident].dropna(subset=["oa_frac_temp_pct", "damper_fb_pct"])',
        "resid = sub.loc[ident",
        label="economizer_metrics fit",
    )
    tail = _slice_function_source(
        func_src,
        "resid = sub.loc[ident",
        "points = (",
        label="economizer_metrics fan hours",
    )
    block = f"{fit}\n\n{tail}"
    _require_substrings(
        block,
        ("len(g) >=", "damper_fb_pct", "fan_hours = round", "int(ident.sum())"),
        label="economizer_metrics",
    )
    return block


def _motor_skipped_inline() -> str:
    from open_fdd.analytics import motor_runtime as mr

    func_src = inspect.getsource(mr.weekly_motor_hours)
    tree = ast.parse(textwrap.dedent(func_src))
    func_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef))
    tier_loop = ""
    for node in func_node.body:
        if not isinstance(node, ast.For):
            continue
        seg = ast.get_source_segment(func_src, node)
        if seg and "tiers.items()" in seg and "ambiguous_binding" in seg:
            tier_loop = textwrap.dedent(seg).strip()
            break
    if not tier_loop:
        raise AnalyticsInlineSourceError("weekly_motor_hours tier / skipped loop not found")
    _require_substrings(
        tier_loop,
        ("min(by_pref)", "ambiguous_binding", "len(keys) >"),
        label="motor_weekly_runtime_skipped",
    )
    return tier_loop


def analytics_notebook_pandas_markdown(name: str) -> str:
    """Inline pandas excerpt for parity notebooks (calculation visible; full twin in shared appendix)."""
    from open_fdd.analytics import core as ec
    from open_fdd.analytics import motor_runtime as mr

    if name == "economizer_points":
        diag = _economizer_diagnostics_source()
        parts = [
            inspect.getsource(ec.build_economizer_delta_points).strip(),
            _economizer_points_inline(diag),
        ]
    elif name == "economizer_metrics":
        diag = _economizer_diagnostics_source()
        parts = [inspect.getsource(ec._econ_fan_on_mask).strip(), _economizer_metrics_inline(diag)]
    elif name == "motor_weekly_runtime_skipped":
        parts = [
            inspect.getsource(mr._motor_value_normalized).strip(),
            inspect.getsource(mr._motor_interval_on).strip(),
            inspect.getsource(mr.weekly_totals_from_sorted_samples).strip(),
            _motor_skipped_inline(),
        ]
    else:
        raise KeyError(name)
    return "\n\n".join(parts)


def validate_analytics_notebook_inline_sources() -> None:
    """Fail notebook generation when inline excerpts cannot be derived from analytics source."""
    for name in ANALYTICS_NOTEBOOK_INLINE:
        ast.parse(analytics_notebook_pandas_markdown(name), filename=name)


def analytics_notebook_pandas_appendices() -> list[tuple[str, str]]:
    """One shared copy of each long analytics twin (markdown appendix anchors)."""
    import inspect

    from open_fdd.analytics.core import economizer_free_cooling_diagnostics
    from open_fdd.analytics.motor_runtime import weekly_motor_hours

    return [
        ("economizer-free-cooling-diagnostics", inspect.getsource(economizer_free_cooling_diagnostics).strip()),
        ("weekly-motor-hours", inspect.getsource(weekly_motor_hours).strip()),
    ]


TWINS = {
    "anomaly_zscore": "open_fdd.analytics.anomaly.detectors:rolling_zscore_flags",
    "anomaly_series_coverage": "open_fdd.analytics.point_stats:anomaly_coverage",
    "bas_vs_web_oat": "open_fdd.analytics.weather_resolver:bas_vs_web_oat_stats",
    "bas_vs_web_points": "open_fdd.analytics.weather_resolver:bas_vs_web_pairs",
    "box_plot_stats": "open_fdd.analytics.box_plot:box_plot_stats",
    "box_plot_outliers": "open_fdd.analytics.box_plot:box_plot_outliers",
    "diurnal_hourly": "open_fdd.analytics.point_stats:diurnal_hourly",
    "economizer_metrics": "open_fdd.analytics.core:economizer_free_cooling_diagnostics",
    "economizer_points": "open_fdd.analytics.core:economizer_free_cooling_diagnostics",
    "mech_cooling_oat_bins": "open_fdd.analytics.core:mech_cooling_oat_bins",
    "meter_daily": "open_fdd.analytics.point_stats:meter_daily",
    "motor_weekly_runtime": "open_fdd.analytics.core:motor_run_hours_weekly",
    "motor_weekly_runtime_skipped": "open_fdd.analytics.motor_runtime:weekly_motor_hours",
    "mv_change_point_daily": "open_fdd.analytics.point_stats:mv_change_points",
    "pid_hunting_proxy": "open_fdd.analytics.point_stats:pid_hunting_proxy",
    "reset_scatter": "open_fdd.analytics.sql_reset_scatter:reset_scatter_pairs",
    "role_timeseries": "open_fdd.analytics.point_stats:role_timeseries",
    "sensor_stats": "open_fdd.analytics.point_stats:sensor_stats",
    "setpoints_latest": "open_fdd.analytics.point_stats:latest_setpoints",
    "zone_comfort": "open_fdd.analytics.point_stats:zone_comfort",
    "zone_percentile_band": "open_fdd.analytics.sql_zone_band:zone_band_pandas",
    "zone_satisfied_fraction": "open_fdd.analytics.sql_zone_fraction:zone_satisfied_fraction_pandas",
}

#: how each query is drawn: kind (bar, line, scatter, band, flags, table), the columns and the axis label
PLOTS = {
    "sensor_stats": dict(kind="bar", x="point_key", y="avg_val", ylabel="mean value (SI of the point)"),
    "diurnal_hourly": dict(kind="line", x="hour_utc", y="avg_val", by="point_key", ngroups=3, ylabel="hourly mean (SI of the point)"),
    "setpoints_latest": dict(kind="bar", x="point_key", y="value", ylabel="latest setpoint value"),
    "role_timeseries": dict(kind="line", x="t", y="value", by="point_key", ngroups=3, ylabel="value (SI of the point)", xtime=True),
    "anomaly_series_coverage": dict(kind="bar", x="point_key", y="n", ylabel="samples in window", horizontal=True, topn=20),
    "pid_hunting_proxy": dict(kind="bar", x="point_key", y="var_val", ylabel="variance (SI^2 of the point)"),
    "meter_daily": dict(kind="line", x="day_ms", y="avg_val", by="point_key", ngroups=3, ylabel="daily mean (SI of the point)", xtime=True),
    "mv_change_point_daily": dict(kind="scatter", x="day_ms", y="delta_avg", by="point_key", ngroups=3,
                                  ylabel="day-over-day change of the daily mean", xtime=True),
    "zone_comfort": dict(kind="bar", x="point_key", y="pct_in_band", ylabel="occupied time in 21-24 degC band [%]"),
    "anomaly_zscore": dict(kind="flags"),
    "box_plot_stats": dict(kind="bar", x="equipment_id", y="median", ylabel="median (SI of the point)"),
    "box_plot_outliers": dict(kind="scatter", x="ts_ms", y="value", by="equipment_id", ngroups=3, ylabel="outlier value (SI of the point)", xtime=True),
    "bas_vs_web_oat": dict(kind="bar", x="equipment_id", y="mae", ylabel="mean absolute error vs web OAT [K]"),
    "bas_vs_web_points": dict(kind="scatter", x="web", y="bas", by="equipment_id", ngroups=2, ylabel="BAS outdoor air temperature [degC]",
                              xlabel="web outdoor air temperature [degC]"),
    "economizer_metrics": dict(kind="bar", x="equipment_id", y="fan_on_hours", ylabel="fan on [h]"),
    "economizer_points": dict(kind="scatter", x="d_or", y="d_mr", by="equipment_id", ngroups=3, ylabel="mixed - return air temperature [K]",
                              xlabel="outdoor - return air temperature [K]"),
    "mech_cooling_oat_bins": dict(kind="line", x="bin_start", y="runtime_hours", by="equipment_id", ngroups=3,
                                  ylabel="compressor run time per outdoor-air bin [h]", xlabel="outdoor air bin start [degC]"),
    "motor_weekly_runtime": dict(kind="bar", x="equipment_id", y="run_hours", by="signal", ngroups=3, ylabel="motor run time [h]"),
    "motor_weekly_runtime_skipped": dict(kind="table"),
    "reset_scatter": dict(kind="scatter", x="x", y="y", by="scatter_id", ngroups=2, ylabel="supply temperature [degC]",
                          xlabel="outdoor air temperature [degC]"),
    "zone_percentile_band": dict(kind="band", x="t_ms", ylabel="zone air temperature [degC]"),
    "zone_satisfied_fraction": dict(kind="line", x="t_ms", y="zone_satisfied_fraction", ylabel="zones inside the comfort band [0-1]"),
}


def analytics_names() -> list[str]:
    """Every analytics query (``sql/analytics/*.sql``)."""
    return _data.analytics_names()


def _describe(name: str) -> str:
    """The first comment line of the query file: what it computes."""
    text = _data.analytics_sql(name)
    first = next((ln.lstrip("- ").strip() for ln in text.splitlines() if ln.startswith("--") and ln.lstrip("- ").strip()), "")
    out = re.sub(r"\s*\([^)]*\)", "", first)
    out = re.sub(r"\bissue\s*#\d+\b", "", out, flags=re.I)
    out = re.sub(r"\s{2,}", " ", out).strip().rstrip(".")
    return out


class Analytic:
    """One analytics query: ``.sql`` (the template), ``.pandas`` / ``.pandas_source`` (the twin) and ``.compare(data)``."""

    def __init__(self, name: str):
        if name not in TWINS:
            raise KeyError(f"{name!r} is not an analytics query; see open_fdd.notebook.analytics_names()")
        self.name = name

    def __repr__(self) -> str:
        return f"Analytic({self.name!r}): {self.description}"

    @property
    def description(self) -> str:
        return _describe(self.name)

    @property
    def sql(self) -> Source:
        """The query text with its fragments inlined. It is a template: the ``{...}`` placeholders (site, points, window) are filled by the ``render_*`` function of ``open_fdd.analytics.sql_*``."""
        from open_fdd.analytics.template_expand import expand_includes

        return Source(expand_includes(_data.analytics_sql(self.name), self.name), "sql")

    @property
    def pandas_name(self) -> str:
        mod, fn = TWINS[self.name].split(":")
        return f"{mod}.{fn}"

    @property
    def pandas(self):
        mod, fn = TWINS[self.name].split(":")
        return getattr(importlib.import_module(mod), fn)

    @property
    def pandas_source(self) -> Source:
        spec = TEXTBOOK_ANALYTICS_PANDAS.get(self.name)
        if spec is not None:
            mod_name, names = spec
            mod = importlib.import_module(mod_name)
            parts: list[str] = []
            if self.name == "motor_weekly_runtime" and hasattr(mod, "ON_THRESHOLD"):
                parts.append(
                    f"ON_THRESHOLD = {mod.ON_THRESHOLD!r}  # normalized run-proof threshold (fraction 0–1)"
                )
            parts.extend(inspect.getsource(getattr(mod, fn)) for fn in names)
            return Source("\n\n".join(parts), "python")
        return Source(inspect.getsource(self.pandas), "python")

    def compare(self, data=None) -> "AnalyticResult":
        """Run DuckDB SQL, the pandas twin, and DataFusion SQL (when installed) on ``data``."""
        data = current(data)
        key = ("analytics", self.name)
        if key not in data._cache:
            data._cache[key] = _evaluate(data, self.name)
        sql, pan, diff, got_df = data._cache[key]
        return AnalyticResult(self, data, sql, pan, diff, got_df)


def _evaluate(data: Data, name: str):
    from open_fdd.notebook import datafusion as df

    from open_fdd.parity import analytics_leg as leg

    if data._leg is None:
        data._leg = leg.Ctx(data.ds)
    ctx, cs = data._leg, leg.CASES[name]
    prep = cs.prepare(ctx) if cs.prepare else {}
    want = leg._frame(cs.ref(ctx, prep))

    def _duckdb_sql():
        if prep.get("core") is not None:
            with leg.database("duckdb", *prep["core"]) as conn:
                return leg._frame(cs.run(ctx, conn, "duckdb", prep))
        if "load" in prep:
            with leg.database("duckdb") as conn:
                prep["load"](conn, "duckdb")
                return leg._frame(cs.run(ctx, conn, "duckdb", prep))
        if data._core is None:
            cm = leg.database("duckdb", ctx.points, ctx.samples)
            data._core = (cm, cm.__enter__())
        return leg._frame(cs.run(ctx, data._core[1], "duckdb", prep))

    def _datafusion_sql(got_duck: pd.DataFrame):
        if not df.available():
            return None, None
        from open_fdd.notebook.analytics_df import analytics_connection

        points, samples = prep["core"] if prep.get("core") is not None else (ctx.points, ctx.samples)
        local_prep = dict(prep) if prep else {}
        try:
            with analytics_connection(points, samples) as conn:
                if "load" in local_prep:
                    local_prep["load"](conn, "datafusion")
                got_df = leg._frame(cs.run(ctx, conn, "datafusion", local_prep))
        except Exception as exc:
            return None, [str(exc)]
        return got_df, leg.compare_frames(got_df, got_duck, cs.key, cs.cols, cs.tol)

    got = _duckdb_sql()
    got_df, df_diff_sql = _datafusion_sql(got)
    pan_diff = leg.compare_frames(got, want, cs.key, cs.cols, cs.tol)
    diff = list(pan_diff)
    if df_diff_sql:
        diff.extend(f"DataFusion vs DuckDB: {m}" if got_df is not None else str(m) for m in df_diff_sql[:3])
    return got, want, diff, got_df


class AnalyticResult:
    """SQL, pandas and optional DataFusion outputs: ``.verdict``, frames and ``.plot()``."""

    def __init__(
        self,
        analytic: Analytic,
        data: Data,
        sql: pd.DataFrame,
        pan: pd.DataFrame,
        diff: list[str],
        datafusion: pd.DataFrame | None = None,
    ):
        self.analytic, self.name, self.data = analytic, analytic.name, data
        self.sql, self.pandas, self.diff = sql, pan, diff
        self.datafusion = datafusion

    @property
    def ok(self) -> bool:
        return not self.diff

    @property
    def verdict(self) -> str:
        return "MATCH" if self.ok else "MISMATCH"

    @property
    def message(self) -> str:
        if self.diff:
            return "; ".join(self.diff[:3])
        if self.sql.empty and self.pandas.empty:
            return "both sides returned no rows on this dataset (nothing compared)"
        return f"{len(self.sql)} rows, the same on both sides"

    def __repr__(self) -> str:
        return f"AnalyticResult({self.name}: {self.verdict}, SQL {len(self.sql)} rows, pandas {len(self.pandas)} rows)"

    def _repr_html_(self) -> str:
        bg, fg = st_.VERDICT_COLOURS[self.verdict]
        return (f"<span style='background:{bg};color:{fg};font-weight:600;padding:2px 9px;border-radius:10px;font-size:12px'>{self.verdict}</span> "
                f"&nbsp;<span style='color:{st_.MUTED}'>{self.message}</span>")

    def show_parity(self) -> None:
        """Every value compared on DuckDB SQL, pandas and DataFusion: the verdict and the first rows. Raises on a mismatch."""
        from open_fdd.notebook.engineering_display import show_analytics_parity

        show_analytics_parity(self)

    def plot(self) -> None:
        """The two outputs on one figure (SQL red, pandas blue, dotted: a match shows them on top of each other), or the first rows as tables."""
        display = st_.ipython_display().display

        if self.sql.empty and self.pandas.empty:
            print("No rows on this dataset.")
            return
        mpl = st_.matplotlib()
        import matplotlib.pyplot as plt

        with mpl.rc_context(st_.STYLE):
            fig = _draw(self)
            if fig is not None:
                plt.show()
        if fig is not None:
            plt.close(fig)
        else:
            print("SQL output (first 12 rows):")
            display(st_.base_style(self.sql.head(12)))
            print("pandas output (first 12 rows):")
            display(st_.base_style(self.pandas.head(12)))


def analytics(name: str) -> Analytic:
    """The analytics query ``name`` (see ``analytics_names()``)."""
    return Analytic(name)


def analytics_frame(names=None, data=None) -> pd.DataFrame:
    """One row per query: rows returned by each side and the verdict."""
    data = current(data)
    rows = []
    for n in (list(names) if names else analytics_names()):
        r = analytics(n).compare(data)
        df_rows = len(r.datafusion) if r.datafusion is not None else None
        rows.append({
            "Query": n,
            "What it computes": r.analytic.description,
            "SQL rows": len(r.sql),
            "pandas rows": len(r.pandas),
            "DataFusion rows": df_rows,
            "Verdict": r.verdict,
        })
    return pd.DataFrame(rows)


def analytics_scoreboard(names=None, data=None) -> None:
    """The MATCH count and the styled table of every query (or ``names``)."""
    display = st_.ipython_display().display

    df = analytics_frame(names, data)
    print(f"MATCH: {int((df['Verdict'] == 'MATCH').sum())}   MISMATCH: {int((df['Verdict'] == 'MISMATCH').sum())}   (total {len(df)} queries)")
    display(st_.base_style(df).map(st_.verdict_css, subset=["Verdict"]))


def analytics_datafusion_coverage(data=None) -> dict:
    """DataFusion analytics leg vs DuckDB on this dataset (``open-fdd[datafusion]`` required)."""
    from open_fdd.notebook import datafusion as df

    data = current(data)
    names = analytics_names()
    executed = match = errors = 0
    if not df.available():
        return {"installed": False, "queries": len(names), "executed": 0, "match_duckdb": 0, "errors": 0}
    for n in names:
        r = analytics(n).compare(data)
        if r.datafusion is None:
            errors += 1
            continue
        executed += 1
        if not any(m.startswith("DataFusion") for m in r.diff):
            match += 1
    return {
        "installed": True,
        "queries": len(names),
        "executed": executed,
        "match_duckdb": match,
        "errors": errors,
        "expected_executed": len(names),
    }


def analytics_stress(equips: int = 2, days: int = 2) -> dict:
    """The nightly analytics stress leg at a small size on DuckDB: a verdict and the SQL time per query. Returns the leg's report."""
    display = st_.ipython_display().display

    from open_fdd.parity import analytics_leg as al, generate

    rep = al.run_analytics(generate(0, equips, days, "basic"), ["duckdb"])
    rows = [{"Query": n, "pandas rows": q.get("pandas_rows"), "pandas ms": q.get("pandas_ms"),
             "SQL ms": q["engines"]["duckdb"].get("sql_ms") if q.get("engines") else None,
             "Verdict": "MATCH" if q["verdict"] == "match" else q["verdict"].upper()} for n, q in sorted(rep["queries"].items())]
    c = rep["counts"]
    print(f"{equips} equipment x {days} days, {rep['rows']} samples: MATCH {c['match']}, MISMATCH {c['mismatch']}, "
          f"error {c['error']}, skipped {c['skipped']}")
    display(st_.base_style(pd.DataFrame(rows)).map(st_.verdict_css, subset=["Verdict"]))
    return rep


# ---------------------------------------------------------------------------------------------------------------- drawing
def _x(df, spec):
    x = df[spec["x"]]
    return pd.to_datetime(x, unit="ms", utc=True) if spec.get("xtime") else x


def _num(v):
    return pd.to_numeric(pd.Series([v]), errors="coerce").iloc[0]


def _draw(res: AnalyticResult):
    import matplotlib.pyplot as plt

    spec, sql, pan = PLOTS[res.name], res.sql, res.pandas
    kind = spec["kind"]
    if kind == "table":
        frame = pan if pan is not None and not pan.empty else sql
        if frame is None or frame.empty:
            return None
        fig, ax = plt.subplots(figsize=(10.0, min(3.2 + 0.35 * min(len(frame), 10), 8.0)))
        ax.axis("off")
        show = frame.head(12)
        ax.table(
            cellText=show.astype(str).values.tolist(),
            colLabels=list(show.columns),
            loc="center",
        )
        ax.set_title(res.name)
        return fig
    fig, ax = plt.subplots(figsize=(10, 3.6))
    if kind == "bar":
        if "by" in spec:
            def tot(df):
                key = df[spec["x"]].astype(str) + " " + df[spec["by"]].astype(str)
                return pd.to_numeric(df[spec["y"]], errors="coerce").groupby(key).sum()
            s, p = tot(sql), tot(pan)
        else:
            s = pd.Series(pd.to_numeric(sql[spec["y"]], errors="coerce").to_numpy(), index=sql[spec["x"]].astype(str).to_numpy())
            p = pd.Series(pd.to_numeric(pan[spec["y"]], errors="coerce").to_numpy(), index=pan[spec["x"]].astype(str).to_numpy())
        labels = list(dict.fromkeys(list(s.index) + list(p.index)))
        if spec.get("horizontal"):
            labels = sorted(labels, key=lambda k: max(_num(s.get(k)), _num(p.get(k))), reverse=True)[: spec.get("topn", 20)]
            dfn = res.datafusion
            dser = (
                pd.Series(pd.to_numeric(dfn[spec["y"]], errors="coerce").to_numpy(), index=dfn[spec["x"]].astype(str).to_numpy())
                if dfn is not None and len(dfn)
                else None
            )
            y = np.arange(len(labels))
            h = 0.25 if dser is not None else 0.4
            ax.barh(y + h, [_num(s.get(k)) for k in labels], h, color=st_.SQL, label="SQL (DuckDB)")
            ax.barh(y, [_num(p.get(k)) for k in labels], h, color=st_.PANDAS, label="pandas")
            if dser is not None:
                ax.barh(y - h, [_num(dser.get(k)) for k in labels], h, color=st_.DATAFUSION, label="DataFusion")
            ax.set_yticks(y)
            ax.set_yticklabels(labels, fontsize=8)
            ax.invert_yaxis()
        else:
            labels = labels[:40]
            i = np.arange(len(labels))
            dfn = res.datafusion
            w = 0.25 if dfn is not None and len(dfn) else 0.4
            ax.bar(i - w, [_num(s.get(k)) for k in labels], w, color=st_.SQL, label="SQL (DuckDB)")
            ax.bar(i, [_num(p.get(k)) for k in labels], w, color=st_.PANDAS, label="pandas")
            if dfn is not None and len(dfn):
                dser = pd.Series(pd.to_numeric(dfn[spec["y"]], errors="coerce").to_numpy(), index=dfn[spec["x"]].astype(str).to_numpy())
                ax.bar(i + w, [_num(dser.get(k)) for k in labels], w, color=st_.DATAFUSION, label="DataFusion")
            ax.set_xticks(i)
            ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=7)
    elif kind in ("line", "scatter"):
        groups = (sql.groupby(spec["by"]).size().sort_values(ascending=False).index[: spec.get("ngroups", 3)] if "by" in spec else [None])
        for g in groups:
            sg = sql if g is None else sql[sql[spec["by"]] == g]
            pg = pan if g is None else pan[pan[spec["by"]] == g]
            sg, pg = sg.sort_values(spec["x"]), pg.sort_values(spec["x"])
            lab = "" if g is None else f" {g}"
            dfg = res.datafusion if res.datafusion is not None and g is None else (
                res.datafusion[res.datafusion[spec["by"]] == g] if res.datafusion is not None and "by" in spec and g is not None else None
            )
            if kind == "line":
                ax.plot(_x(sg, spec), sg[spec["y"]], "-", color=st_.SQL, lw=2, alpha=0.6, label="SQL (DuckDB)" + lab)
                ax.plot(_x(pg, spec), pg[spec["y"]], ":", lw=1.2, color=st_.PANDAS, label="pandas" + lab)
                if dfg is not None and len(dfg):
                    ax.plot(_x(dfg.sort_values(spec["x"]), spec), dfg[spec["y"]], "-.", color=st_.DATAFUSION, lw=1.4,
                            alpha=0.75, label="DataFusion" + lab)
            else:
                ax.scatter(_x(sg, spec), sg[spec["y"]], s=18, marker="o", alpha=0.5, label="SQL (DuckDB)" + lab)
                ax.scatter(_x(pg, spec), pg[spec["y"]], s=8, marker="x", color=st_.PANDAS, linewidths=0.8, label="pandas" + lab)
                if dfg is not None and len(dfg):
                    ax.scatter(_x(dfg, spec), dfg[spec["y"]], s=10, marker=".", color=st_.DATAFUSION, label="DataFusion" + lab)
    elif kind == "band":
        t = pd.to_datetime(sql[spec["x"]], unit="ms", utc=True)
        tp = pd.to_datetime(pan[spec["x"]], unit="ms", utc=True)
        ax.fill_between(t, sql["p10"].astype(float), sql["p90"].astype(float), color=st_.SQL, alpha=0.25, label="SQL p10-p90")
        ax.plot(t, sql["p50"].astype(float), color=st_.SQL, lw=2, alpha=0.7, label="SQL p50")
        ax.plot(tp, pan["p10"].astype(float), ":", color=st_.PANDAS, lw=1.2, label="pandas p10 / p50 / p90")
        ax.plot(tp, pan["p50"].astype(float), ":", color=st_.PANDAS, lw=1.2)
        ax.plot(tp, pan["p90"].astype(float), ":", color=st_.PANDAS, lw=1.2)
    elif kind == "flags":      # the series with the most flags, flags marked by each engine
        leg_ctx = res.data._leg
        top = sql.groupby("point_key").size().idxmax() if len(sql) else leg_ctx.long["point_key"].iloc[0]
        s = leg_ctx.long[leg_ctx.long["point_key"] == top].sort_values("ts_ms")
        ax.plot(pd.to_datetime(s["ts_ms"], unit="ms", utc=True), s["value"], color="grey", lw=0.8, label=top)
        for d, name, m, c in ((sql, "SQL flag", "o", st_.SQL), (pan, "pandas flag", "x", st_.PANDAS)):
            d = d[d["point_key"] == top]
            if len(d):
                ss = s[s["ts_ms"].isin(d["ts_ms"])]
                ax.scatter(pd.to_datetime(ss["ts_ms"], unit="ms", utc=True), ss["value"], marker=m, color=c, s=30 if m == "o" else 14,
                           label=name, alpha=0.6)
    ax.set_ylabel(spec.get("ylabel", ""))
    if spec.get("xlabel"):
        ax.set_xlabel(spec["xlabel"])
    ax.set_title(res.name.replace("_", " ").capitalize())
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    return fig
