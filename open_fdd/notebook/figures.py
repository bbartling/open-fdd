"""Figures and episode tables of one rule result: signals, then the pandas and SQL fault lanes (0/1) at the bottom, as the app draws them.

Moved from ``examples/notebooks/nbhelpers.py``; they take a :class:`open_fdd.notebook.rules.Result` instead of module state.
"""
from __future__ import annotations

import pandas as pd

from open_fdd.notebook import _data, style as st_
from open_fdd.notebook.style import fmt_delta, fmt_duration, fmt_ts
from open_fdd.notebook.text import param_unit

SYMBOL = {"DEG_C": "degC", "PA": "Pa", "PERCENT": "%", "boolean": "0/1", "L-PER-SEC": "L/s", "KiloW": "kW",
          "W": "W", "A": "A", "fraction": "0-1", "count": "count", "PERCENT_RH": "%RH", "KiloW-HR": "kWh"}
HOUR = pd.Timedelta(hours=1)
DELTA = "Δ pandas − SQL"
DELTA_DF = "Δ SQL − DataFusion"
MAX_EPISODES = 6   # an episode table up to this many rows is shown whole; a longer one shows the longest few


def unit(ds, role: str) -> str:
    """The SI unit label of a role: the dataset's declared unit, else the contract scale."""
    u = ds.units.get(role)
    if u:
        return {"°C": "degC"}.get(u, u)
    scale = _data.role_scales().get(role)
    return SYMBOL.get(scale, scale or "")


# ---------------------------------------------------------------------------------------------------------------- lanes
def sql_lane(res, equip):
    """The SQL 0/1 fault lane of one equipment (``timeline_sql`` of the rule), or None."""
    from open_fdd.notebook.render import render_sql

    tl = render_sql(res.rule_id, res.tuning, "timeline_sql")
    if not tl:
        return None
    df = res.data.conn.execute(tl).df()
    df = df[df["equipment_id"] == equip]
    if "series_id" in df.columns:
        # Per-sensor sweeps (SV-*) return one lane per sensor, several rows per timestamp. The reported equipment total is the
        # worst sensor (policy.sql_rows_by_equipment), so draw that sensor's lane: summing or OR-ing sensors does not match it.
        held = (df["confirmed"] > 0) * df["held_seconds"]
        per_series = held.groupby(df["series_id"]).sum()
        if len(per_series):
            df = df[df["series_id"] == per_series.idxmax()]
    df = df.sort_values("ts_epoch")
    idx = pd.to_datetime(df["ts_epoch"], unit="s", utc=True)
    return pd.Series(df["confirmed"].astype(float).to_numpy(), index=idx)


def datafusion_lane(res, equip):
    """The DataFusion 0/1 fault lane of one equipment, or None when DataFusion is not installed."""
    from open_fdd.notebook import datafusion as df
    from open_fdd.notebook.render import render_sql
    from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion

    if not df.available():
        return None
    tl = render_sql(res.rule_id, res.tuning, "timeline_sql")
    if not tl:
        return None
    ad = res.data._load_datafusion()
    sql = prepare_rule_sql_for_datafusion(tl)
    try:
        data = ad._ctx.sql(sql).to_pydict()
    except Exception as exc:
        print(f"DataFusion lane failed: {exc}")
        return None
    if not data:
        return None
    df_frame = pd.DataFrame(data)
    df_frame = df_frame[df_frame["equipment_id"] == equip]
    if "series_id" in df_frame.columns:
        held = (df_frame["confirmed"] > 0) * df_frame["held_seconds"]
        per_series = held.groupby(df_frame["series_id"]).sum()
        if len(per_series):
            df_frame = df_frame[df_frame["series_id"] == per_series.idxmax()]
    df_frame = df_frame.sort_values("ts_epoch")
    idx = pd.to_datetime(df_frame["ts_epoch"], unit="s", utc=True)
    return pd.Series(df_frame["confirmed"].astype(float).to_numpy(), index=idx)


def pandas_lane(res, equip):
    """The pandas 0/1 fault lane of one equipment, or None (an aggregate result has no per-sample mask)."""
    from open_fdd.parity.pandas_ref import pandas_rule_result

    data = res.data
    df = data.frames[equip].copy()
    _, _, r = pandas_rule_result(
        res.rule_id, df, data.weather, float(data.ds.step_seconds), res.tuning
    )
    m = r.confirmed_fault
    return None if m is None else m.astype(float)


# ---------------------------------------------------------------------------------------------------------------- episodes
def episodes(lane, step_seconds):
    """[(start, end)] of the 0/1 lane: end is the last fault sample plus one step (so duration = samples x step)."""
    if lane is None or len(lane) == 0:
        return []
    step = pd.Timedelta(seconds=float(step_seconds))
    on = lane.to_numpy() > 0.5
    idx = lane.index
    out, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        if start is not None and (not v or i == len(on) - 1):
            last = i if v else i - 1
            out.append((idx[start], idx[last] + step))
            start = None
    return out


def _dur_h(ep):
    return (ep[1] - ep[0]) / HOUR


def _cluster(pe, se):
    """Pair pandas and SQL episodes that overlap: [(pandas episodes, SQL episodes)] sorted by start."""
    items = sorted([("p", e) for e in pe] + [("s", e) for e in se], key=lambda t: t[1][0])
    groups, cur, cur_end = [], [], None
    for tag, e in items:
        if cur and e[0] < cur_end:
            cur.append((tag, e))
            cur_end = max(cur_end, e[1])
        else:
            if cur:
                groups.append(cur)
            cur, cur_end = [(tag, e)], e[1]
    if cur:
        groups.append(cur)
    return [([e for t, e in g if t == "p"], [e for t, e in g if t == "s"]) for g in groups]


def _span(eps):
    """(start, end, duration h, count) of one side of a cluster, or None."""
    if not eps:
        return None
    return eps[0][0], eps[-1][1], sum(_dur_h(e) for e in eps), len(eps)


def _ep_cells(side):
    if side is None:
        return "—", "—", "—"
    a, b, h, n = side
    return fmt_ts(a), fmt_ts(b), fmt_duration(h) + (f" (×{n})" if n > 1 else "")


def main_episode(pe, se):
    pool = se or pe
    return max(pool, key=_dur_h) if pool else None


def episodes_table(equip, pe, se, main, limit=MAX_EPISODES):
    """Episodes on one equipment, pandas next to SQL. More than ``limit``: the ``limit - 1`` longest and a count of the rest."""
    from IPython.display import display

    groups = _cluster(pe, se)
    n = len(groups)
    keep = n if n <= limit else limit - 1
    longest = sorted(range(n), key=lambda i: -max(_dur_h(e) for e in groups[i][0] + groups[i][1]))[:keep]
    rows = []
    for i in sorted(longest):
        pg, sg = groups[i]
        ps, ss = _span(pg), _span(sg)
        a, b, c = _ep_cells(ps)
        d, e, f = _ep_cells(ss)
        rows.append({"#": f"{i + 1}" + (" (main)" if main in (pg + sg) else ""), "pandas start": a, "pandas end": b, "pandas duration": c,
                     "SQL start": d, "SQL end": e, "SQL duration": f, DELTA: fmt_delta(ps[2] - ss[2]) if ps and ss else "—"})
    print(f"Episodes on {equip}: {len(pe)} pandas, {len(se)} SQL" + (f"; the {keep} longest of {n} are listed, {n - keep} more not shown" if n > limit else ""))
    display(st_.base_style(pd.DataFrame(rows)))


# ---------------------------------------------------------------------------------------------------------------- inputs
def threshold_links(res, have):
    """{parameter key: history column} for parameters whose link to a plotted input is unambiguous.

    The tuning catalog has no explicit role field per parameter. A link is drawn only when the catalog marks the parameter
    as an absolute temperature (kind ``absolute_temperature``, unit DEG_C, used by the SQL) and the rule reads exactly one
    temperature role: the threshold can then only apply to that role. Margins, differences, pressures and flows are never drawn.
    """
    t = _data.tuning().get(res.rule_id)
    if not t:
        return {}
    cat = _data.catalog().get(res.rule_id, {})
    roles = [r for r in list(cat.get("required_roles", [])) + list(cat.get("optional_roles", [])) if r in have]
    temps = [r for r in roles if unit(res.data.ds, r) == "degC"]
    out = {}
    for k, p in t["parameters"].items():
        if p.get("kind") == "absolute_temperature" and p.get("unit") == "DEG_C" and p.get("effect_in_sql", True) and len(temps) == 1:
            out[k] = temps[0]
    return out


def load_inputs(res, equip):
    cat = _data.catalog().get(res.rule_id, {})
    roles = list(dict.fromkeys(list(cat.get("required_roles", [])) + list(cat.get("optional_roles", []))))
    have = {c["name"] for c in res.data.ds.history_columns}
    cols = [r for r in roles if r in have]
    data = None
    if cols:
        q = "SELECT timestamp_utc, " + ", ".join(f'"{c}"' for c in cols) + " FROM history WHERE equipment_id = ? ORDER BY 1"
        data = res.data.conn.execute(q, [equip]).df().set_index("timestamp_utc")
        data.index = pd.to_datetime(data.index, utc=True)
    return cols, data, have


def _groups(ds, cols):
    g: dict[str, list[str]] = {}
    for c in cols[:8]:
        g.setdefault(unit(ds, c) or "-", []).append(c)
    return dict(list(g.items())[:3])


def window(main):
    """2 h before the episode start to 2 h after its end; at least 6 h, at most 24 h."""
    a, b = main
    lo, hi = a - 2 * HOUR, b + 2 * HOUR
    if hi - lo < 6 * HOUR:
        mid = a + (b - a) / 2
        lo, hi = mid - 3 * HOUR, mid + 3 * HOUR
    if hi - lo > 24 * HOUR:
        hi = lo + 24 * HOUR
    return lo, hi


# ---------------------------------------------------------------------------------------------------------------- figures
def overview(res, equip, data, cols, pe, se, de, win):
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    ds = res.data.ds
    fig, ax = plt.subplots(figsize=(10, 1.9))
    if cols and data is not None:
        ax.plot(data.index, data[cols[0]], color=st_.MUTED, lw=0.7)
        ax.set_ylabel(f"{cols[0].replace('_', ' ')[:26]}\n[{unit(ds, cols[0]) or '-'}]", fontsize=7)
    else:
        ax.set_yticks([])
    for a, b in pe + se + de:
        ax.axvspan(a, b, color=st_.BAND, alpha=0.9, lw=0)
    ax.axvspan(win[0], win[1], facecolor="none", edgecolor=st_.INK, ls="--", lw=0.8)
    extra = f", {len(de)} DataFusion" if de else ""
    ax.set_title(
        f"{res.rule_id} · {equip} · {ds.days}-day overview: {len(pe)} pandas, {len(se)} SQL{extra} episodes "
        "(dashed box = zoom below)"
    )
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(mdates.AutoDateLocator()))
    ax.set_xlabel("Time (UTC)")
    plt.show()
    plt.close(fig)


def zoom(res, equip, data, groups, links, pd_lane, sql_lane_, df_lane_, main, win):
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    lo, hi = win
    a, b = main
    ng = max(len(groups), 1)
    lane_axes = 3 if getattr(res, "datafusion_installed", False) else 2
    fig, axes = plt.subplots(
        ng + lane_axes, 1, sharex=True, figsize=(10, 1.7 * ng + 1.2 * lane_axes + 0.6),
        gridspec_kw={"height_ratios": [3] * ng + [1] * lane_axes},
    )
    pad = pd.Timedelta(minutes=30)
    if not groups:
        axes[0].text(0.5, 0.5, "inputs are derived roles (no plain history column)", ha="center", transform=axes[0].transAxes)
    for ax, (u, cs) in zip(axes, groups.items()):
        w = data.loc[lo - pad:hi + pad]
        for c in cs:
            ax.plot(w.index, w[c], label=c.replace("_", " "))
        for k, col in links.items():
            if col in cs:
                p = _data.tuning()[res.rule_id]["parameters"][k]
                value = (res.tuning or {}).get(k, p["default"])
                ax.axhline(value, color=st_.THRESH, ls="--", lw=1.0)
                ax.annotate(f"{p.get('label', k)}: {float(value):.3g} {param_unit(p)}", xy=(1, value),
                            xycoords=("axes fraction", "data"), xytext=(-4, 3), textcoords="offset points", ha="right", va="bottom",
                            fontsize=7, color=st_.THRESH)
        ax.set_ylabel(f"[{u}]")
        ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    lanes = [(pd_lane, "pandas", st_.PANDAS), (sql_lane_, "SQL", st_.SQL)]
    if lane_axes == 3:
        lanes.append((df_lane_, "DataFusion", st_.DATAFUSION))
    for ax, (lane, name, colour) in zip(axes[-lane_axes:], lanes):
        if lane is not None:
            w = lane.loc[lo - pad:hi + pad]
            ax.step(w.index, w.values, where="post", color=colour, lw=1.2)
            ax.fill_between(w.index, 0, w.values, step="post", color=colour, alpha=0.3)
        else:
            ax.text(0.5, 0.5, "no lane", ha="center", va="center", transform=ax.transAxes, fontsize=8, color=st_.MUTED)
        ax.set_ylim(-0.1, 1.2)
        ax.set_yticks([0, 1])
        ax.set_ylabel(f"{name} fault\n[0/1]")
    for ax in axes:
        ax.axvspan(a, min(b, hi), color=st_.BAND, alpha=0.55, lw=0, zorder=0)
        ax.axvline(a, color=st_.INK, lw=0.7)
        if b <= hi:
            ax.axvline(b, color=st_.INK, lw=0.7)
    axes[0].set_xlim(lo, hi)
    top = axes[0]
    top.set_title(f"{res.rule_id} · {equip} · main episode {fmt_ts(a)} to {fmt_ts(b)} ({fmt_duration(_dur_h(main))})", pad=22)
    top.annotate(f"start {fmt_ts(a)}", xy=(a, 1), xycoords=("data", "axes fraction"), xytext=(-3, 3), textcoords="offset points",
                 ha="right", va="bottom", fontsize=7, annotation_clip=False)
    top.annotate(f"end {fmt_ts(b)}" if b <= hi else "continues past the window", xy=(min(b, hi), 1), xycoords=("data", "axes fraction"),
                 xytext=(3 if b <= hi else -3, 3), textcoords="offset points", ha="left" if b <= hi else "right", va="bottom", fontsize=7,
                 annotation_clip=False)
    axes[-1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(mdates.AutoDateLocator()))
    axes[-1].set_xlabel("Time (UTC)")
    plt.show()
    plt.close(fig)


def _metric_plots(res) -> None:
    """Overview + detail figures for metric/utility rules (no fault lanes)."""
    import matplotlib.pyplot as plt
    from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY

    pk = METRIC_PRIMARY_KEY[res.rule_id]
    hrs = res.ev.hours or {}
    equips = sorted(hrs.keys())
    if not equips:
        print("No equipment assessed on this dataset.")
        return
    pan_vals, sql_vals = [], []
    for e in equips:
        row = hrs[e]
        pan_vals.append(row[0] if row and row[0] is not None else float("nan"))
        sql_vals.append(row[1] if row and len(row) > 1 and row[1] is not None else float("nan"))
    fig, ax = plt.subplots(figsize=(8.0, 3.2))
    xs = list(range(len(equips)))
    ax.bar([x - 0.18 for x in xs], pan_vals, width=0.35, label="pandas")
    ax.bar([x + 0.18 for x in xs], sql_vals, width=0.35, label="SQL")
    ax.set_xticks(xs)
    ax.set_xticklabels(equips, rotation=35, ha="right")
    ax.set_title(f"{res.rule_id} · {pk} by equipment (overview)")
    ax.legend(loc="upper right")
    fig.tight_layout()
    plt.show()
    plt.close(fig)
    top = max(equips, key=lambda e: (sql_vals[equips.index(e)] or 0.0, pan_vals[equips.index(e)] or 0.0))
    i = equips.index(top)
    fig2, ax2 = plt.subplots(figsize=(6.0, 2.2))
    ax2.axis("off")
    ax2.set_title(f"{res.rule_id} · {top} (zoom)")
    ax2.table(
        cellText=[[top, f"{pan_vals[i]:.4g}", f"{sql_vals[i]:.4g}"]],
        colLabels=["equipment", f"pandas {pk}", f"SQL {pk}"],
        loc="center",
    )
    fig2.tight_layout()
    plt.show()
    plt.close(fig2)


def draw(res, equip: str) -> None:
    """The episode table, the overview of the whole dataset and the zoom on the main episode of one equipment."""
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

    if res.rule_id in METRIC_RULE_IDS:
        _metric_plots(res)
        return
    step = res.data.ds.step_seconds
    sl = sql_lane(res, equip)
    dl = datafusion_lane(res, equip) if res.datafusion_installed else None
    pl = pandas_lane(res, equip) if res.ev.ref is not None else None
    if sl is None:
        print("SQL lane missing: " + (_data.pack()["rules"][res.rule_id].get("timeline_reason") or "this rule has no timeline_sql"))
    if pl is None and res.ev.ref is not None:
        print("pandas lane missing: the twin returned no per-sample mask (an aggregate result).")
    pe, se, de = episodes(pl, step), episodes(sl, step), episodes(dl, step)
    cols, data, have = load_inputs(res, equip)
    main = main_episode(pe, se)
    if main is None:
        if pl is None and sl is None:
            print("No per-sample fault lane, so no episode table or figure for this rule.")
            return
        idx = pl.index if pl is not None else sl.index
        if len(idx) == 0:
            print("No per-sample fault lane, so no episode table or figure for this rule.")
            return
        step_td = pd.Timedelta(seconds=float(step))
        main = (idx[0], idx[-1] + step_td)
        print("No fault episodes on this dataset; drawing parity lanes over the full window.")
    episodes_table(equip, pe, se, main)
    win = window(main)
    overview(res, equip, data, cols, pe, se, de, win)
    zoom(res, equip, data, _groups(res.data.ds, cols), threshold_links(res, have), pl, sl, dl, main, win)
