"""Helpers for the parity notebooks (fault rules). Kept out of the open_fdd package on purpose.

``setup()`` builds the synthetic SI dataset, loads it into Python DuckDB with the shipped pack, runs every SQL rule and
every pandas twin once, and compares them with ``open_fdd.parity.compare``. ``show_rule(rule_id)`` then draws one rule.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import matplotlib

if "ipykernel" not in sys.modules:   # in a notebook the inline backend draws the figure
    matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "tests" / "parity", Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import nbstyle as st_  # noqa: E402  shared look and formats
from nbstyle import fmt_delta, fmt_duration, fmt_raw, fmt_ts  # noqa: E402,F401

from open_fdd.parity import Policy, compare, generate, reference  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result, weather_frame  # noqa: E402

SYMBOL = {"DEG_C": "degC", "PA": "Pa", "PERCENT": "%", "boolean": "0/1", "L-PER-SEC": "L/s", "KiloW": "kW",
          "W": "W", "A": "A", "fraction": "0-1", "count": "count", "PERCENT_RH": "%RH", "KiloW-HR": "kWh"}
HOUR = pd.Timedelta(hours=1)


def _docs_units():
    """scripts/nf/docs_units.py (the docs generators' unit helpers), loaded by path."""
    spec = importlib.util.spec_from_file_location("ofdd_docs_units", ROOT / "scripts" / "nf" / "docs_units.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Ctx:
    pass


C = Ctx()


def setup(seed: int = 0, equips: int = 2, days: int = 7):
    """Generate the data, load DuckDB, run all SQL rules and all pandas twins, compare."""
    from adapters import DuckDBAdapter   # tests/parity/adapters.py

    C.ds = ds = generate(seed=seed, equips=equips, days=days, profile="basic")
    C.adapter = DuckDBAdapter()
    C.adapter.load(ds)
    C.conn, C.pack = C.adapter._conn, C.adapter._pack
    C.sql_rows = C.adapter.run()
    C.errors = dict(C.adapter.stats.get("errors", {}))
    C.ref = reference(ds)
    C.policy = Policy.default(profile="basic", dataset=None)
    C.verdict = compare(C.sql_rows, C.ref, C.policy)
    C.frames = {e["equipment_id"]: equip_frame(ds, e["equipment_id"]) for e in ds.equipment}
    C.weather = weather_frame(ds)
    C.catalog = {r["id"]: r for r in json.loads((ROOT / "sql/fdd/generated/fdd-catalog.json").read_text(encoding="utf-8"))["rules"]}
    st_.apply_style()
    C.du = _docs_units()
    C.tuning = {r["rule_id"]: r for r in json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
    C.contract = json.loads((ROOT / "sql/fdd/input_contract.json").read_text(encoding="utf-8"))["roles"]
    return ds


def status(rule_id: str) -> str:
    """MATCH, KNOWN DIFFERENCE, MISMATCH, or why there is no comparison."""
    v = C.verdict
    if any(k.endswith(" " + rule_id) for k in C.errors) or rule_id not in C.sql_rows:
        return "SQL ERROR"
    if rule_id not in C.ref:
        return "NO PANDAS TWIN"
    if rule_id in v.diverged:
        return "KNOWN DIFFERENCE" if rule_id in C.policy.known else "MISMATCH"
    if rule_id in v.per_rule or rule_id in v.no_run_proof:
        return "MATCH"
    return "NOT COMPARED"


def all_statuses(ids) -> dict:
    return {r: status(r) for r in ids}


def _hours(rule_id):
    """{equipment: [pandas_h or None, sql_h or None]}"""
    from open_fdd.parity.policy import sql_rows_by_equipment

    out = {}
    for e, item in C.ref.get(rule_id, {}).items():
        out[e] = [item.get("pandas"), None]
    for e, row in sql_rows_by_equipment(C.sql_rows.get(rule_id)).items():
        h = row.get("fault_hours")
        out.setdefault(e, [None, None])[1] = None if h is None else float(h)
    return out


def _unit(role):
    u = C.ds.units.get(role)
    if u:
        return {"°C": "degC"}.get(u, u)
    scale = (C.contract.get(role) or {}).get("scale")
    return SYMBOL.get(scale, scale or "")


def _sql_lane(rule_id, equip):
    tl = C.pack["rules"][rule_id].get("timeline_sql")
    if not tl:
        return None
    df = C.conn.execute(tl).df()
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


def _pandas_lane(rule_id, equip):
    df = C.frames[equip].copy()
    df.attrs = copy.deepcopy(C.frames[equip].attrs)
    _, _, res = pandas_rule_result(rule_id, df, C.weather, float(C.ds.step_seconds))
    m = res.confirmed_fault
    return None if m is None else m.astype(float)




# ----------------------------------------------------------------------------------------------------------------------
# verdicts, totals, scoreboard
# ----------------------------------------------------------------------------------------------------------------------

def _totals(rule_id):
    """(pandas_h, sql_h) summed over equipment; None when that side has no number."""
    hrs = _hours(rule_id)
    out = []
    for i in (0, 1):
        vals = [v[i] for v in hrs.values() if v[i] is not None]
        out.append(sum(vals) if vals else None)
    return tuple(out)


def verdict(rule_id: str) -> str:
    """Scoreboard verdict: MATCH, KNOWN DIFFERENCE, MISMATCH, SQL ONLY, NO FAULT (agree, nothing fired), or the raw status."""
    s = status(rule_id)
    if s == "NO PANDAS TWIN":
        return "SQL ONLY"
    if s == "MATCH":
        p, q = _totals(rule_id)
        return "NO FAULT" if not (p or 0) and not (q or 0) else "MATCH"
    return s


def fires(rule_id: str) -> bool:
    """True when the rule gets its own section: a fault on this dataset, or any verdict other than NO FAULT / SQL ONLY."""
    return verdict(rule_id) not in ("NO FAULT", "SQL ONLY")


def _kinds(rule_id):
    return ", ".join(C.catalog.get(rule_id, {}).get("equipment_kinds") or []) or "any"


def _desc(rule_id):
    return C.catalog.get(rule_id, {}).get("description") or ""


def _dur(h):
    return "n/a" if h is None else fmt_duration(h)


def _delta(p, q):
    return "n/a" if p is None or q is None else fmt_delta(p - q)


def scoreboard_df(ids=None) -> pd.DataFrame:
    ids = ids or sorted(C.pack["rules"])
    rows = []
    for rid in ids:
        p, q = _totals(rid)
        rows.append({"Rule": rid, "What it detects": _desc(rid), "Equipment": _kinds(rid), "pandas": _dur(p), "SQL": _dur(q),
                     "Δ pandas − SQL": _delta(p, q), "Verdict": verdict(rid)})
    return pd.DataFrame(rows)


def scoreboard():
    """Verdict counts, the styled table of every rule, then the summary chart."""
    from IPython.display import display

    df = scoreboard_df()
    counts = df["Verdict"].value_counts()
    print("   ".join(f"{k}: {v}" for k, v in counts.items()), f"   (total {len(df)} rules)")
    display(st_.base_style(df).map(st_.verdict_css, subset=["Verdict"]))
    scoreboard_chart()


def scoreboard_chart():
    import matplotlib.pyplot as plt

    rows = []
    for rid in sorted(C.pack["rules"]):
        if verdict(rid) in ("MATCH", "KNOWN DIFFERENCE", "MISMATCH"):
            p, q = _totals(rid)
            rows.append((rid, p or 0.0, q or 0.0))
    rows = [r for r in rows if r[1] or r[2]]
    rows.sort(key=lambda r: max(r[1], r[2]))
    n = len(rows)
    fig, ax = plt.subplots(figsize=(10, max(3.0, 0.24 * n + 1.2)))
    y = list(range(n))
    ax.barh([i + 0.19 for i in y], [r[1] for r in rows], 0.38, color=st_.PANDAS, label="pandas")
    ax.barh([i - 0.19 for i in y], [r[2] for r in rows], 0.38, color=st_.SQL, label="SQL")
    ax.set_yticks(y)
    ax.set_ylim(-0.7, n - 0.3)
    ax.set_yticklabels([r[0] for r in rows], fontsize=7)
    ax.set_xlabel("Fault time, summed over equipment [h]")
    ax.set_title("Fault time per firing rule, pandas vs SQL")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower right")
    plt.show()


# ----------------------------------------------------------------------------------------------------------------------
# episodes
# ----------------------------------------------------------------------------------------------------------------------

def episodes(lane):
    """[(start, end)] of the 0/1 lane: end is the last fault sample plus one step (so duration = samples x step)."""
    if lane is None or len(lane) == 0:
        return []
    step = pd.Timedelta(seconds=float(C.ds.step_seconds))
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


def _main_episode(pe, se):
    pool = se or pe
    return max(pool, key=_dur_h) if pool else None


RAW = "raw h (pandas / SQL)"
DELTA = "Δ pandas − SQL"


def episodes_table(equip, pe, se, main, ph, sh, limit=12):
    from IPython.display import display

    groups = _cluster(pe, se)
    longest = sorted(range(len(groups)), key=lambda i: -max(_dur_h(e) for e in groups[i][0] + groups[i][1]))[:limit]
    rows = []
    for i in sorted(longest):
        pg, sg = groups[i]
        ps, ss = _span(pg), _span(sg)
        a, b, c = _ep_cells(ps)
        d, e, f = _ep_cells(ss)
        raw = f"{ps[2]:.2f}" if ps else "—"
        raw += " / " + (f"{ss[2]:.2f}" if ss else "—")
        rows.append({"#": f"{i + 1}" + (" (main)" if main in (pg + sg) else ""), "pandas start": a, "pandas end": b, "pandas duration": c,
                     "SQL start": d, "SQL end": e, "SQL duration": f, DELTA: fmt_delta(ps[2] - ss[2]) if ps and ss else "—", RAW: raw})
    df = pd.DataFrame(rows)
    df.loc[len(df)] = {"#": "Total", "pandas start": "", "pandas end": "", "pandas duration": _dur(ph), "SQL start": "", "SQL end": "",
                       "SQL duration": _dur(sh), DELTA: _delta(ph, sh), RAW: f"{fmt_raw(ph)} / {fmt_raw(sh)}"}
    sty = (st_.base_style(df).set_properties(subset=[RAW], **{"color": st_.MUTED, "font-size": "11px"})
           .set_properties(subset=pd.IndexSlice[[len(df) - 1], :], **{"font-weight": "600", "border-top": "1px solid #9ca3af"}))
    n = len(groups)
    print(f"Episodes on {equip}: {len(pe)} pandas, {len(se)} SQL" + (f"; the {limit} longest of {n} are listed" if n > limit else ""))
    display(sty)
    for name, eps, rep in (("pandas", pe, ph), ("SQL", se, sh)):
        lane_h = sum(_dur_h(e) for e in eps)
        if eps and rep is not None and abs(lane_h - rep) > 1e-6:
            print(f"Note: the {name} fault lane adds up to {fmt_duration(lane_h)} ({lane_h:.2f} h), the reported {name} total is {fmt_duration(rep)} ({rep:.2f} h).")


def _equip_table(rule_id, hrs):
    from IPython.display import display
    from open_fdd.parity.policy import sql_rows_by_equipment

    srows = sql_rows_by_equipment(C.sql_rows.get(rule_id))
    rows, share_label = [], None
    share_col = "Share of operating time (pandas / SQL)"
    for e, (p, q) in sorted(hrs.items()):
        row = srows.get(e, {})
        den = None
        for col, lab in (("active_hours", "active (proven-on) time"), ("covered_hours", "covered time")):
            v = row.get(col)
            if v is not None and pd.notna(v) and float(v) > 0:
                den, share_label = float(v), share_label or lab
                break
        if den and q is not None:
            share = (f"{100 * p / den:.1f} %" if p is not None else "—") + f" / {100 * q / den:.1f} %"
        else:
            share = "n/a"
        rows.append({"Equipment": e, "pandas": _dur(p), "SQL": _dur(q), DELTA: _delta(p, q), share_col: share, RAW: f"{fmt_raw(p)} / {fmt_raw(q)}"})
    df = pd.DataFrame(rows)
    if share_label is None:
        df = df.drop(columns=[share_col])
    display(st_.base_style(df).set_properties(subset=[RAW], **{"color": st_.MUTED, "font-size": "11px"}))
    if share_label:
        print(f"Share = fault time divided by the {share_label} the SQL rule reports.")


# ----------------------------------------------------------------------------------------------------------------------
# rule tuner
# ----------------------------------------------------------------------------------------------------------------------

def threshold_links(rule_id, have):
    """{parameter key: history column} for parameters whose link to a plotted input is unambiguous.

    The tuning catalog has no explicit role field per parameter. A link is drawn only when the catalog marks the parameter
    as an absolute temperature (kind ``absolute_temperature``, unit DEG_C, used by the SQL) and the rule reads exactly one
    temperature role: the threshold can then only apply to that role. Margins, differences, pressures and flows are never drawn.
    """
    t = C.tuning.get(rule_id)
    if not t:
        return {}
    cat = C.catalog.get(rule_id, {})
    roles = [r for r in list(cat.get("required_roles", [])) + list(cat.get("optional_roles", [])) if r in have]
    temps = [r for r in roles if _unit(r) == "degC"]
    out = {}
    for k, p in t["parameters"].items():
        if p.get("kind") == "absolute_temperature" and p.get("unit") == "DEG_C" and p.get("effect_in_sql", True) and len(temps) == 1:
            out[k] = temps[0]
    return out


def tuner_table(rule_id, links):
    """Styled table of the rule's tunable parameters from sql/fdd/tuning_catalog.json (SI units, defaults)."""
    from IPython.display import display

    t = C.tuning.get(rule_id)
    if not t or not t.get("parameters"):
        print("Rule tuner: this rule has no tunable parameters.")
        return
    rows = []
    for k, p in t["parameters"].items():
        unit, _ = C.du.param_unit(p)
        shown = ("1 (on)" if p["default"] else "0 (off)") if p.get("unit") == "boolean" else C.du.fmt(p["default"])
        note = "dashed line on the input plot" if k in links else ("no effect in SQL" if not p.get("effect_in_sql", True) else "")
        rows.append({"Parameter": k, "Description": p.get("label", ""), "Default": shown, "SI unit": unit,
                     "Range": f"{C.du.fmt(p['min'])} to {C.du.fmt(p['max'])}", "In the figure": note})
    df = pd.DataFrame(rows)
    sty = (st_.base_style(df).set_properties(subset=["Default"], **{"font-weight": "600", "text-align": "right"})
           .set_properties(subset=["Range", "In the figure"], **{"color": st_.MUTED}))
    print(f"Rule tuner: {len(rows)} tunable parameter(s), defaults in SI (sql/fdd/tuning_catalog.json).")
    display(sty)


# ----------------------------------------------------------------------------------------------------------------------
# figures
# ----------------------------------------------------------------------------------------------------------------------

def _load_inputs(rule_id, equip):
    cat = C.catalog.get(rule_id, {})
    roles = list(dict.fromkeys(list(cat.get("required_roles", [])) + list(cat.get("optional_roles", []))))
    have = {c["name"] for c in C.ds.history_columns}
    cols = [r for r in roles if r in have]
    data = None
    if cols:
        q = "SELECT timestamp_utc, " + ", ".join(f'"{c}"' for c in cols) + " FROM history WHERE equipment_id = ? ORDER BY 1"
        data = C.conn.execute(q, [equip]).df().set_index("timestamp_utc")
        data.index = pd.to_datetime(data.index, utc=True)
    return cols, data, have


def _groups(cols):
    g: dict[str, list[str]] = {}
    for c in cols[:8]:
        g.setdefault(_unit(c) or "-", []).append(c)
    return dict(list(g.items())[:3])


def _window(main):
    """2 h before the episode start to 2 h after its end; at least 6 h, at most 24 h."""
    a, b = main
    lo, hi = a - 2 * HOUR, b + 2 * HOUR
    if hi - lo < 6 * HOUR:
        mid = a + (b - a) / 2
        lo, hi = mid - 3 * HOUR, mid + 3 * HOUR
    if hi - lo > 24 * HOUR:
        hi = lo + 24 * HOUR
    return lo, hi


def _overview(rule_id, equip, data, cols, pe, se, window):
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 1.9))
    if cols and data is not None:
        ax.plot(data.index, data[cols[0]], color=st_.MUTED, lw=0.7)
        ax.set_ylabel(f"{cols[0].replace('_', ' ')[:26]}\n[{_unit(cols[0]) or '-'}]", fontsize=7)
    else:
        ax.set_yticks([])
    for a, b in pe + se:
        ax.axvspan(a, b, color=st_.BAND, alpha=0.9, lw=0)
    ax.axvspan(window[0], window[1], facecolor="none", edgecolor=st_.INK, ls="--", lw=0.8)
    ax.set_title(f"{rule_id} · {equip} · 7-day overview: {len(pe)} pandas, {len(se)} SQL episodes (dashed box = zoom below)")
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(mdates.AutoDateLocator()))
    ax.set_xlabel("Time (UTC)")
    plt.show()


def _zoom(rule_id, equip, data, groups, links, pd_lane, sql_lane, main, window):
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    lo, hi = window
    a, b = main
    ng = max(len(groups), 1)
    fig, axes = plt.subplots(ng + 2, 1, sharex=True, figsize=(10, 1.7 * ng + 2.4), gridspec_kw={"height_ratios": [3] * ng + [1, 1]})
    pad = pd.Timedelta(minutes=30)
    if not groups:
        axes[0].text(0.5, 0.5, "inputs are derived roles (no plain history column)", ha="center", transform=axes[0].transAxes)
    for ax, (u, cs) in zip(axes, groups.items()):
        w = data.loc[lo - pad:hi + pad]
        for c in cs:
            ax.plot(w.index, w[c], label=c.replace("_", " "))
        for k, col in links.items():
            if col in cs:
                p = C.tuning[rule_id]["parameters"][k]
                ax.axhline(p["default"], color=st_.THRESH, ls="--", lw=1.0)
                ax.annotate(f"{p.get('label', k)}: {float(p['default']):.3g} {C.du.param_unit(p)[0]}", xy=(1, p["default"]),
                            xycoords=("axes fraction", "data"), xytext=(-4, 3), textcoords="offset points", ha="right", va="bottom",
                            fontsize=7, color=st_.THRESH)
        ax.set_ylabel(f"[{u}]")
        ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    for ax, lane, name, colour in ((axes[-2], pd_lane, "pandas", st_.PANDAS), (axes[-1], sql_lane, "SQL", st_.SQL)):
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
    top.set_title(f"{rule_id} · {equip} · main episode {fmt_ts(a)} to {fmt_ts(b)} ({fmt_duration(_dur_h(main))})", pad=22)
    top.annotate(f"start {fmt_ts(a)}", xy=(a, 1), xycoords=("data", "axes fraction"), xytext=(-3, 3), textcoords="offset points",
                 ha="right", va="bottom", fontsize=7, annotation_clip=False)
    top.annotate(f"end {fmt_ts(b)}" if b <= hi else "continues past the window", xy=(min(b, hi), 1), xycoords=("data", "axes fraction"),
                 xytext=(3 if b <= hi else -3, 3), textcoords="offset points", ha="left" if b <= hi else "right", va="bottom", fontsize=7,
                 annotation_clip=False)
    axes[-1].xaxis.set_major_formatter(mdates.ConciseDateFormatter(mdates.AutoDateLocator()))
    axes[-1].set_xlabel("Time (UTC)")
    plt.show()


def _badge(v):
    bg, fg = st_.VERDICT_COLOURS.get(v, ("#e5e7eb", "#374151"))
    return f'<span style="background:{bg};color:{fg};font-weight:600;padding:2px 9px;border-radius:10px;font-size:12px">{v}</span>'


def show_rule(rule_id: str):
    """One rule: verdict, per-equipment and episode tables, 7-day overview, zoom on the main episode, rule tuner."""
    from IPython.display import HTML, display

    v = verdict(rule_id)
    hrs = _hours(rule_id)
    if not hrs:
        display(HTML(f"<b>{rule_id}</b> {_badge(v)} No equipment was assessed on this dataset."))
        return
    equip = max(hrs, key=lambda e: ((hrs[e][1] or 0.0), (hrs[e][0] or 0.0)))
    ph, sh = hrs[equip]
    display(HTML(f"<b>{rule_id}</b> &nbsp;{_badge(v)} &nbsp;<span style='color:{st_.MUTED}'>plotted equipment: {equip} (most fault time)</span>"))
    if status(rule_id) == "KNOWN DIFFERENCE":
        display(HTML("<div style='border-left:3px solid #e0a100;background:#fff8e1;padding:4px 10px;font-size:12px'>"
                     f"<b>Known difference.</b> {C.policy.known[rule_id]}</div>"))
    if status(rule_id) == "MISMATCH":
        display(HTML("<b style='color:#b91c1c'>UNEXPECTED MISMATCH: not on the known-difference list.</b>"))
    _equip_table(rule_id, hrs)

    sql_lane = _sql_lane(rule_id, equip)
    pd_lane = _pandas_lane(rule_id, equip) if rule_id in C.ref else None
    if sql_lane is None:
        print("SQL lane missing: " + (C.pack["rules"][rule_id].get("timeline_reason") or "this rule has no timeline_sql"))
    if pd_lane is None and rule_id in C.ref:
        print("pandas lane missing: the twin returned no per-sample mask (an aggregate result).")
    pe, se = episodes(pd_lane), episodes(sql_lane)
    cols, data, have = _load_inputs(rule_id, equip)
    links = threshold_links(rule_id, have)
    main = _main_episode(pe, se)
    if main is not None:
        episodes_table(equip, pe, se, main, ph, sh)
        win = _window(main)
        _overview(rule_id, equip, data, cols, pe, se, win)
        _zoom(rule_id, equip, data, _groups(cols), links, pd_lane, sql_lane, main, win)
    else:
        print("No per-sample fault lane, so no episode table or figure for this rule.")
    tuner_table(rule_id, links)


def nofault_table(ids):
    """One compact table for the rules that never fire on this dataset and for the SQL-only aggregates."""
    from IPython.display import display

    rows = []
    for rid in ids:
        p, q = _totals(rid)
        rows.append({"Rule": rid, "What it detects": _desc(rid), "Equipment": _kinds(rid), "Verdict": verdict(rid), "pandas": _dur(p), "SQL": _dur(q)})
    display(st_.base_style(pd.DataFrame(rows)).map(st_.verdict_css, subset=["Verdict"]))
