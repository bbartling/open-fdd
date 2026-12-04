"""Helpers for the parity notebooks (fault rules). Kept out of the open_fdd package on purpose.

``setup()`` builds the synthetic SI dataset, loads it into Python DuckDB with the shipped pack, runs every SQL rule and
every pandas twin once, and compares them with ``open_fdd.parity.compare``. ``show_rule(rule_id)`` then draws one rule.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import matplotlib

if "ipykernel" not in sys.modules:   # in a notebook the inline backend draws the figure
    matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "tests" / "parity"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from open_fdd.parity import Policy, compare, generate, reference  # noqa: E402
from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result, weather_frame  # noqa: E402

SYMBOL = {"DEG_C": "degC", "PA": "Pa", "PERCENT": "%", "boolean": "0/1", "L-PER-SEC": "L/s", "KiloW": "kW",
          "W": "W", "A": "A", "fraction": "0-1", "count": "count", "PERCENT_RH": "%RH", "KiloW-HR": "kWh"}
DAY = pd.Timedelta(hours=24)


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
    df = df[df["equipment_id"] == equip].sort_values("ts_epoch")
    idx = pd.to_datetime(df["ts_epoch"], unit="s", utc=True)
    return pd.Series(df["confirmed"].astype(float).to_numpy(), index=idx)


def _pandas_lane(rule_id, equip):
    df = C.frames[equip].copy()
    df.attrs = copy.deepcopy(C.frames[equip].attrs)
    _, _, res = pandas_rule_result(rule_id, df, C.weather, float(C.ds.step_seconds))
    m = res.confirmed_fault
    return None if m is None else m.astype(float)


def show_rule(rule_id: str):
    """Print the verdict of one rule and draw inputs, pandas fault lane and SQL fault lane for one equipment."""
    st = status(rule_id)
    hrs = _hours(rule_id)
    if not hrs:
        print(f"{rule_id}: {st}. No equipment was assessed on this dataset.")
        return
    # the equipment with the most SQL fault hours (else the most pandas hours)
    equip = max(hrs, key=lambda e: ((hrs[e][1] or 0.0), (hrs[e][0] or 0.0)))
    ph, sh = hrs[equip]
    fmt = lambda x: "n/a" if x is None else f"{x:.2f} h"  # noqa: E731
    print(f"{rule_id}: {st}   equipment {equip}: pandas {fmt(ph)}, SQL {fmt(sh)}")
    print("all equipment: " + "; ".join(f"{e} pandas {fmt(a)} / SQL {fmt(b)}" for e, (a, b) in sorted(hrs.items())))
    if st == "KNOWN DIFFERENCE":
        print("Known difference: " + C.policy.known[rule_id])
    if st == "MISMATCH":
        print("UNEXPECTED MISMATCH: not on the known-difference list.")
    if (ph or 0) == 0 and (sh or 0) == 0:
        print("No fault on this dataset.")
        return
    sql_lane = _sql_lane(rule_id, equip)
    pd_lane = _pandas_lane(rule_id, equip) if rule_id in C.ref else None
    if sql_lane is None:
        print("SQL lane missing: " + (C.pack["rules"][rule_id].get("timeline_reason") or "this rule has no timeline_sql"))
    if pd_lane is None and rule_id in C.ref:
        print("pandas lane missing: the twin returned no per-sample mask (an aggregate result).")
    lanes = [s for s in (sql_lane, pd_lane) if s is not None]
    lo = hi = None
    if lanes:
        both = pd.concat(lanes)
        if (both > 0).any():
            first = both[both > 0].index.min()
            lo, hi = first - DAY / 4, first + DAY * 3 / 4
    cat = C.catalog.get(rule_id, {})
    roles = (list(cat.get("required_roles", [])) + list(cat.get("optional_roles", [])))[:8]
    have = {c["name"] for c in C.ds.history_columns}
    cols = [r for r in roles if r in have]
    data = None
    if cols:
        q = "SELECT timestamp_utc, " + ", ".join(f'"{c}"' for c in cols) + " FROM history WHERE equipment_id = ? ORDER BY 1"
        data = C.conn.execute(q, [equip]).df().set_index("timestamp_utc")
        data.index = pd.to_datetime(data.index, utc=True)
    groups: dict[str, list[str]] = {}
    for c in cols:
        groups.setdefault(_unit(c) or "-", []).append(c)
    groups = dict(list(groups.items())[:3])
    nrow = max(len(groups), 1) + 2
    ratios = [3] * max(len(groups), 1) + [1, 1]
    fig, axes = plt.subplots(nrow, 1, sharex=True, figsize=(10, 5), dpi=70, gridspec_kw={"height_ratios": ratios})
    if not groups:
        axes[0].text(0.5, 0.5, "inputs are derived roles (no plain history column)", ha="center", transform=axes[0].transAxes)
    for ax, (u, cs) in zip(axes, groups.items()):
        for c in cs:
            ax.plot(data.index, data[c], lw=1, label=c)
        ax.set_ylabel(f"[{u}]", fontsize=8)
        ax.legend(fontsize=6, loc="upper right", ncol=2)
        ax.grid(alpha=0.3)
    for ax, lane, name, colour in ((axes[-2], pd_lane, "pandas", "tab:blue"), (axes[-1], sql_lane, "SQL", "tab:red")):
        if lane is not None:
            ax.step(lane.index, lane.values, where="post", color=colour, lw=1)
            ax.fill_between(lane.index, 0, lane.values, step="post", color=colour, alpha=0.25)
        else:
            ax.text(0.5, 0.5, "no lane", ha="center", va="center", transform=ax.transAxes, fontsize=8)
        ax.set_ylim(-0.1, 1.2)
        ax.set_yticks([0, 1])
        ax.set_ylabel(f"{name}\nfault", fontsize=8)
    if lo is not None:
        axes[-1].set_xlim(lo, hi)
    axes[-1].tick_params(axis="x", labelsize=7, rotation=20)
    fig.suptitle(f"{rule_id}  {equip}   pandas {fmt(ph)} vs SQL {fmt(sh)}   {st}", fontsize=10)
    fig.tight_layout()
    plt.show()
