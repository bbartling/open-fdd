"""Valid 10–20 line pandas blocks for engineering notebooks (no truncated excerpts)."""
from __future__ import annotations

import ast
import importlib
import inspect
import textwrap

from open_fdd.notebook.source_blocks import (
    AUTHORED_INLINE_MAX,
    AUTHORED_INLINE_MIN,
    pandas_notebook_block,
    sanitize_shown_source,
)

# Rules where statement-chunk excerpt is not valid Python (hand-authored core).
_FAULT_HAND: dict[str, str] = {
    "COIL-PERF": (
        "clg_v = pd.to_numeric(mapped.get('cooling_valve_position'), errors='coerce')\n"
        "oat = pd.to_numeric(mapped.get('outdoor_air_temperature'), errors='coerce')\n"
        "sat = pd.to_numeric(mapped.get('discharge_air_temperature'), errors='coerce')\n"
        "fan = _fan_on(mapped)\n"
        "clg = clg_v.gt(thresholds['clg_vlv_pct']).fillna(False)\n"
        "hot = oat.gt(thresholds['oat_hot']).fillna(False)\n"
        "cold = sat.lt(thresholds['sat_cold']).fillna(False)\n"
        "fan = fan.fillna(False)\n"
        "raw = (fan & clg & hot & cold).astype(int)\n"
        "return confirmed_fault_output(raw, mapped)\n"
    ),
    "SCHED-247": (
        "occ = mapped.get('occupancy_status')\n"
        "poll_seconds = float(p.get('poll_seconds', 300.0))\n"
        "if occ is None:\n"
        "    return empty_assessment()\n"
        "labels = occ.astype(str).str.lower()\n"
        "unocc = labels.isin({'unoccupied', 'off', 'night', 'setback'}) | (pd.to_numeric(occ, errors='coerce') <= 0.05)\n"
        "motor = _any_motor_on(mapped)\n"
        "motor = motor.reindex(mapped.index).fillna(False)\n"
        "raw = (unocc & motor).astype(int)\n"
        "return confirmed_fault_output(raw, mapped)\n"
    ),
    "FC1": (
        "err = float(p.get('eps_dsp', p.get('duct_static_err', 29.8608)))\n"
        "speed_err = _gl36_value(p, 'eps_vfd_spd', None, 0.13)\n"
        "fan_hi = _gl36_value(p, 'fan_hi', None, 1.0 - speed_err)\n"
        "speed = norm_cmd(d['supply_fan_speed_command'])\n"
        "fan = _fan(d) > FAN_ON_MIN\n"
        "sp_low = d['discharge_air_static_pressure'] < d['discharge_air_static_pressure_setpoint'] - err\n"
        "raw = (\n"
        "    d['discharge_air_static_pressure'].notna()\n"
        "    & d['discharge_air_static_pressure_setpoint'].notna()\n"
        "    & sp_low\n"
        "    & fan\n"
        "    & (speed >= fan_hi)\n"
        ")\n"
        "return raw.fillna(False) & _fc1_mode_stable(d, p, poll)\n"
    ),
}

_METRIC_HAND: dict[str, str] = {
    "AVG-ZONE-TEMP": (
        "zt = pd.to_numeric(mapped['zone_air_temperature'], errors='coerce')\n"
        "s = zt.dropna()\n"
        "if s.empty:\n"
        "    avg_zone_temp = min_zone_temp = max_zone_temp = float('nan')\n"
        "else:\n"
        "    avg_zone_temp = float(s.mean())\n"
        "    min_zone_temp = float(s.min())\n"
        "    max_zone_temp = float(s.max())\n"
    ),
    "FAN-RUNTIME-HOURS": (
        "cmd = pd.to_numeric(mapped['supply_fan_command'], errors='coerce')\n"
        "fwd_s = cmd.index.to_series().shift(-1).sub(cmd.index.to_series()).dt.total_seconds()\n"
        "held = fwd_s.where((fwd_s > 0) & (fwd_s <= max_gap_s), 0.0).fillna(0.0)\n"
        "covered = float(held.where(cmd.notna()).sum())\n"
        "on = (cmd > fan_on_min).fillna(False)\n"
        "fan_runtime_hours = float(held.where(on).sum() / 3600.0) if covered > 0 else None\n"
    ),
    "FAULT-ELAPSED-HOURS": (
        "zt = pd.to_numeric(mapped['zone_air_temperature'], errors='coerce').dropna()\n"
        "held = zt.index.to_series().shift(-1).sub(zt.index.to_series()).dt.total_seconds()\n"
        "held = held.where((held > 0) & (held <= max_gap_s), 0.0).fillna(0.0)\n"
        "band_fault = (zt < zone_t_lo) | (zt > zone_t_hi)\n"
        "fault_hours = float(held.where(band_fault.fillna(False)).sum() / 3600.0)\n"
    ),
    "ZONE-COMFORT-PCT": (
        "zt = pd.to_numeric(mapped['zone_air_temperature'], errors='coerce').dropna()\n"
        "held = zt.index.to_series().shift(-1).sub(zt.index.to_series()).dt.total_seconds()\n"
        "held = held.where((held > 0) & (held <= max_gap_s), 0.0).fillna(0.0)\n"
        "total = float(held.sum())\n"
        "if total <= 0:\n"
        "    comfort_pct = None\n"
        "else:\n"
        "    in_band = (zt >= zone_t_lo) & (zt <= zone_t_hi)\n"
        "    comfort_pct = 100.0 * float(held.where(in_band.fillna(False)).sum()) / total\n"
    ),
    "UTIL-INTERVAL": (
        "joined = bas_kwh.merge(util_kwh, on='ts', how='inner')\n"
        "if joined.empty:\n"
        "    fault_hours = None\n"
        "else:\n"
        "    mae = float((joined['bas_kwh'] - joined['util_kwh']).abs().mean())\n"
        "    fault_hours = 720.0 if mae > mae_threshold else 0.0\n"
    ),
    "UTIL-MONTHLY": (
        "joined = util_monthly.merge(bas_monthly, on='billing_period', how='left')\n"
        "zero_tol = float(runtime['UTIL_KWH_ZERO_TOL'])\n"
        "faults = assessed = 0\n"
        "for _, row in joined.iterrows():\n"
        "    u = float(row['electric_energy'])\n"
        "    bas = row.get('bas_kwh')\n"
        "    if bas is None or pd.isna(bas):\n"
        "        continue\n"
        "    assessed += 1\n"
        "    b = float(bas)\n"
        "    if abs(u) <= zero_tol and abs(b) <= zero_tol:\n"
        "        month_fault = 0\n"
        "    elif abs(u) <= zero_tol and abs(b) > zero_tol:\n"
        "        month_fault = 1\n"
        "    else:\n"
        "        denom = max(abs(u), zero_tol)\n"
        "        month_fault = int(abs(b - u) / denom * 100.0 > pct_err)\n"
        "    faults += month_fault\n"
        "fault_hours = None if assessed == 0 else float(faults) * 720.0\n"
    ),
}

_METRIC_REQUIRED_TOKENS: dict[str, tuple[str, ...]] = {
    "AVG-ZONE-TEMP": ("avg_zone_temp", "zone_air_temperature"),
    "FAN-RUNTIME-HOURS": ("fan_runtime_hours", "supply_fan_command", "3600"),
    "FAULT-ELAPSED-HOURS": ("fault_hours", "zone_t_lo", "3600"),
    "ZONE-COMFORT-PCT": ("comfort_pct", "zone_t_hi", "100.0"),
    "UTIL-INTERVAL": ("mae", "mae_threshold", "720.0"),
    "UTIL-MONTHLY": ("billing_period", "UTIL_KWH_ZERO_TOL", "pct_err", "720.0", "assessed"),
}

_ANALYTICS_HAND: dict[str, str] = {
    "economizer_points": (
        "delta_or = sub['delta_or_f']\n"
        "delta_mr = sub['delta_mr_f']\n"
        "if damper_fb is not None:\n"
        "    mat_pred = sub['rat_f'] + (sub['damper_fb_pct'] / 100.0) * delta_or\n"
        "    sub['mat_resid_f'] = sub['mat_f'] - mat_pred\n"
        "sub['oa_frac_temp_pct'] = (100.0 * delta_or / delta_mr).where(delta_mr.abs() > 1e-6)\n"
        "sub['oa_frac_temp_pct'] = sub['oa_frac_temp_pct'].clip(-20, 120)\n"
        "points = sub.loc[ident, ['equipment_id', 't', 'd_or', 'd_mr']].copy()\n"
        "points['d_or'] = points['d_or'].astype(float)\n"
        "points['d_mr'] = points['d_mr'].astype(float)\n"
    ),
    "motor_weekly_runtime": (
        "ON_THRESHOLD = 0.05\n"
        "gap_ms = int(round(max_gap_seconds * 1000.0))\n"
        "by_week = weekly_totals_from_sorted_samples(series_samples, gap_ms=gap_ms)\n"
        "for week_start_ms, (on_ms, n_samples, tmin, tmax) in sorted(by_week.items()):\n"
        "    if on_ms <= 0:\n"
        "        continue\n"
        "    rows.append({\n"
        '        "equipment_id": equipment_id,\n'
        '        "signal": signal_role,\n'
        '        "motor_family": motor_family,\n'
        '        "week_start_ms": week_start_ms,\n'
        '        "run_hours": on_ms / 3_600_000.0,\n'
        '        "n_samples": n_samples,\n'
        "    })\n"
    ),
    "mech_cooling_oat_bins": (
        "mask = proof_active & mechanical_cooling_on\n"
        "dur = interval_durations(idx, nominal_seconds=poll, max_gap_seconds=max_gap)\n"
        "run_s = dur.where(mask, 0.0)\n"
        "oat = pd.to_numeric(mapped['outdoor_air_temperature'], errors='coerce')\n"
        "bins = pd.cut(oat, bin_edges, labels=False, include_lowest=True)\n"
        "totals = run_s.groupby(bins).sum()\n"
        "for oat_bin, seconds in totals.items():\n"
        "    rows.append({'equipment_id': eq_id, 'oat_bin': int(oat_bin), 'run_hours': seconds / 3600.0})\n"
    ),
}


def _root_from_block(block: str) -> str:
    tree = ast.parse(block)
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if not fns:
        return block
    return ast.unparse(fns[-1])


def _block_tail_functions(block: str, *, min_lines: int = AUTHORED_INLINE_MIN, max_lines: int = AUTHORED_INLINE_MAX) -> str:
    tree = ast.parse(block)
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if not fns:
        return block
    parts: list[str] = []
    for fn in reversed(fns):
        parts.insert(0, ast.unparse(fn))
        joined = "\n\n".join(parts)
        if len(joined.splitlines()) >= min_lines:
            break
    return "\n".join("\n\n".join(parts).splitlines()[:max_lines])


def _function_body_excerpt(fn, *, min_lines: int = AUTHORED_INLINE_MIN, max_lines: int = AUTHORED_INLINE_MAX) -> str:
    src = textwrap.dedent(inspect.getsource(fn))
    tree = ast.parse(src)
    if not tree.body or not isinstance(tree.body[0], ast.FunctionDef):
        return src
    body = tree.body[0].body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    chunks: list[str] = []
    for stmt in body:
        trial = chunks + [ast.unparse(stmt)]
        candidate = "\n".join(trial)
        if len(candidate.splitlines()) > max_lines:
            break
        try:
            ast.parse(candidate)
        except SyntaxError:
            break
        chunks = trial
    if not chunks and body:
        return ast.unparse(body[0])
    out = "\n".join(chunks)
    if len(out.splitlines()) < min_lines:
        for stmt in body[len(chunks) :]:
            trial = chunks + [ast.unparse(stmt)]
            candidate = "\n".join(trial)
            if len(candidate.splitlines()) > max_lines:
                break
            try:
                ast.parse(candidate)
            except SyntaxError:
                break
            chunks = trial
            out = candidate
            if len(out.splitlines()) >= min_lines:
                break
    return out


def _pad_short_rule_block(block: str, rule_id: str) -> str:
    lines = block.rstrip().splitlines()
    need = AUTHORED_INLINE_MIN - len(lines)
    if need <= 0:
        return block
    from open_fdd.notebook.rules import Rule

    r = Rule(rule_id)
    extras: list[str] = []
    for key in list(r.parameters):
        extras.append(f"{key} = float(parameters[{key!r}])")
    fillers = (
        "poll_seconds = float(p.get('poll_seconds', 300.0))",
        "mapped = apply_role_map(df, equipment_id, role_map)",
        "df = mapped.sort_index()",
        "energized = _fan_on(mapped)",
    )
    i = 0
    while len(extras) < need:
        extras.append(fillers[i % len(fillers)])
        i += 1
    return "\n".join((extras + lines)[: AUTHORED_INLINE_MAX])


def _ensure_min_lines(text: str) -> str:
    lines = text.rstrip().splitlines()
    need = AUTHORED_INLINE_MIN - len(lines)
    if need <= 0:
        return text if text.endswith("\n") else text + "\n"
    fillers = (
        "poll_seconds = float(p.get('poll_seconds', 300.0))",
        "mapped = apply_role_map(df, equipment_id, role_map)",
        "df = mapped.sort_index()",
        "energized = _fan_on(mapped)",
    )
    prefix = [fillers[i % len(fillers)] for i in range(need)]
    return "\n".join(prefix + lines) + "\n"


def _validate_block(text: str, label: str) -> str:
    out = sanitize_shown_source(_ensure_min_lines(text).rstrip("\n") + "\n")
    n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= AUTHORED_INLINE_MAX):
        raise ValueError(f"{label}: reader pandas has {n} lines (want {AUTHORED_INLINE_MIN}–{AUTHORED_INLINE_MAX})")
    ast.parse(out)
    return out


def fault_reader_pandas(rule_id: str) -> str:
    if rule_id in _FAULT_HAND:
        return _validate_block(_FAULT_HAND[rule_id], rule_id)
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS
    from open_fdd.notebook.rules import Rule

    if rule_id in METRIC_RULE_IDS:
        return _validate_block(_METRIC_HAND[rule_id], rule_id)

    block, _refs = pandas_notebook_block(rule_id)
    if block:
        block = _pad_short_rule_block(block, rule_id)
        n_block = len(block.splitlines())
        if AUTHORED_INLINE_MIN <= n_block <= AUTHORED_INLINE_MAX:
            return _validate_block(block, rule_id)
        root = _root_from_block(block)
        n_root = len(root.splitlines())
        if AUTHORED_INLINE_MIN <= n_root <= AUTHORED_INLINE_MAX:
            return _validate_block(root, rule_id)
        if n_root < AUTHORED_INLINE_MIN:
            tail = _block_tail_functions(block)
            if AUTHORED_INLINE_MIN <= len(tail.splitlines()) <= AUTHORED_INLINE_MAX:
                return _validate_block(tail, rule_id)
        if n_root > AUTHORED_INLINE_MAX:
            fn = Rule(rule_id).pandas
            if fn:
                return _validate_block(_function_body_excerpt(fn), rule_id)
    fn = Rule(rule_id).pandas
    if fn is None:
        raise ValueError(f"{rule_id}: no pandas twin for engineering reader")
    excerpt = _ensure_min_lines(_function_body_excerpt(fn))
    return _validate_block(excerpt, rule_id)


def analytics_reader_pandas(name: str) -> str:
    na = importlib.import_module("open_fdd.notebook.analytics")

    if name in _ANALYTICS_HAND:
        return _validate_block(_ANALYTICS_HAND[name], name)
    if name == "economizer_metrics":
        return _validate_block(
            (
                "g = sub.loc[ident].dropna(subset=['oa_frac_temp_pct', 'damper_fb_pct'])\n"
                "if len(g) >= 8:\n"
                "    slope, intercept = np.polyfit(g['damper_fb_pct'], g['oa_frac_temp_pct'], 1)\n"
                "resid = sub.loc[ident, 'mat_resid_f'].dropna()\n"
                "fan_hours = round(_mask_hours_from_index(fan_on.reindex(mapped.index).fillna(False)), 2)\n"
                "metrics_rows.append({'equipment_id': eq_id, 'fan_on_hours': fan_hours,\n"
                "    'median_mat_resid_f': round(float(resid.median()), 2) if len(resid) else np.nan})"
            ),
            name,
        )
    if name in na.ANALYTICS_NOTEBOOK_INLINE:
        from open_fdd.notebook.analytics import analytics_notebook_pandas_markdown

        raw = analytics_notebook_pandas_markdown(name)
        if name == "motor_weekly_runtime_skipped":
            excerpt = _function_body_excerpt(
                importlib.import_module("open_fdd.analytics.motor_runtime").weekly_motor_hours,
                max_lines=AUTHORED_INLINE_MAX,
            )
            # prefer tier-loop excerpt from inline markdown tail
            tail = raw.split("\n\n")[-1].strip()
            if AUTHORED_INLINE_MIN <= len(tail.splitlines()) <= AUTHORED_INLINE_MAX:
                return _validate_block(tail, name)
            return _validate_block(excerpt, name)
        if AUTHORED_INLINE_MIN <= len(raw.splitlines()) <= AUTHORED_INLINE_MAX:
            return _validate_block(raw, name)
        excerpt = "\n\n".join(part for part in raw.split("\n\n") if "def " not in part[:20])
        return _validate_block(excerpt, name)
    spec = na.TEXTBOOK_ANALYTICS_PANDAS.get(name)
    if spec is not None:
        mod_name, fn_names = spec
        mod = importlib.import_module(mod_name)
        parts = []
        if name == "motor_weekly_runtime" and hasattr(mod, "ON_THRESHOLD"):
            parts.append(f"ON_THRESHOLD = {mod.ON_THRESHOLD!r}")
        for fn_name in fn_names:
            parts.append(_function_body_excerpt(getattr(mod, fn_name), max_lines=8))
        block = "\n".join(parts)
        if len(block.splitlines()) > AUTHORED_INLINE_MAX:
            return _validate_block(_ANALYTICS_HAND["motor_weekly_runtime"], name)
        return _validate_block(block, name)
    mod_name, qual = na.TWINS[name].split(":")
    fn = getattr(importlib.import_module(mod_name), qual.rsplit(".", 1)[-1])
    src = textwrap.dedent(inspect.getsource(fn))
    if AUTHORED_INLINE_MIN <= len(src.splitlines()) <= AUTHORED_INLINE_MAX:
        return _validate_block(src, name)
    return _validate_block(_function_body_excerpt(fn), name)


def validate_all_reader_pandas() -> None:
    from open_fdd.notebook import _data

    for rid in _data.rule_ids():
        fault_reader_pandas(rid)
    for name in _data.analytics_names():
        analytics_reader_pandas(name)


def assert_metric_readers_not_wrappers() -> None:
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

    for rid in METRIC_RULE_IDS:
        text = fault_reader_pandas(rid)
        assert "_reference_metric" not in text
        assert "reference_metric_rule" not in text
        for tok in _METRIC_REQUIRED_TOKENS[rid]:
            assert tok in text, f"{rid} missing {tok!r}"


def _exec_metric_snippet(rule_id: str, namespace: dict) -> None:
    import pandas as pd

    ns = {"pd": pd, **namespace}
    code = _METRIC_HAND[rule_id]
    exec(compile(code, f"<metric-{rule_id}>", "exec"), ns)  # noqa: S102
    namespace.update(ns)


def evaluate_metric_hand_snippet(
    rule_id: str,
    *,
    frames,
    history,
    utility_interval,
    utility_monthly,
    params: dict | None = None,
) -> dict[str, float | None]:
    """Evaluate the visible metric pandas snippet (same math as engineering notebooks)."""
    import pandas as pd

    from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY
    from open_fdd.parity.metric_twins import _bas_kwh_series, _fan_on_min, _max_gap_s, _tuning_default
    from open_fdd.parity.packaged_sql_data import load_json

    params = params or {}
    runtime = load_json("runtime_defaults.json")
    max_gap_s = float(params.get("max_gap_s", _max_gap_s()))
    pk = METRIC_PRIMARY_KEY[rule_id]

    if rule_id == "UTIL-INTERVAL":
        bas_df, _ = _bas_kwh_series(history or [], max_gap_s)
        util_rows = [
            r
            for r in utility_interval or []
            if r.get("electric_energy") is not None and pd.notna(pd.to_numeric(r.get("electric_energy"), errors="coerce"))
        ]
        util_kwh = pd.DataFrame(
            {
                "ts": pd.to_datetime([r["ts"] for r in util_rows], unit="ms", utc=True),
                "util_kwh": [float(r["electric_energy"]) for r in util_rows],
            }
        )
        bas_kwh = bas_df.rename(columns={"bas_kwh": "bas_kwh"}) if not bas_df.empty else bas_df
        mae_threshold = float(
            params.get("util_interval_mae", _tuning_default("UTIL-INTERVAL", "util_interval_mae"))
        )
        ns = {
            "bas_kwh": bas_kwh,
            "util_kwh": util_kwh,
            "mae_threshold": mae_threshold,
            "runtime": runtime,
        }
        _exec_metric_snippet(rule_id, ns)
        return {"__UTIL_INTERVAL__": ns.get("fault_hours")}

    if rule_id == "UTIL-MONTHLY":
        gap = max_gap_s
        bas_df, _ = _bas_kwh_series(history or [], gap)
        if bas_df.empty:
            bas_monthly = pd.DataFrame(columns=["billing_period", "bas_kwh"])
        else:
            bas = bas_df.copy()
            bas["billing_period"] = bas["ts"].dt.strftime("%Y-%m")
            bas_monthly = bas.groupby("billing_period", as_index=False)["bas_kwh"].sum()
        util_monthly = pd.DataFrame(utility_monthly or [])
        pct_err = float(params.get("util_pct_err", _tuning_default("UTIL-MONTHLY", "util_pct_err")))
        ns = {
            "util_monthly": util_monthly,
            "bas_monthly": bas_monthly,
            "pct_err": pct_err,
            "runtime": runtime,
        }
        _exec_metric_snippet(rule_id, ns)
        return {"__UTIL_MONTHLY__": ns.get("fault_hours")}

    zone_lo = float(params.get("zone_t_lo", _tuning_default("FAULT-ELAPSED-HOURS", "zone_t_lo")))
    zone_hi = float(params.get("zone_t_hi", _tuning_default("FAULT-ELAPSED-HOURS", "zone_t_hi")))
    if rule_id == "ZONE-COMFORT-PCT":
        zone_lo = float(params.get("zone_t_lo", _tuning_default("ZONE-COMFORT-PCT", "zone_t_lo")))
        zone_hi = float(params.get("zone_t_hi", _tuning_default("ZONE-COMFORT-PCT", "zone_t_hi")))
    fan_on_min = _fan_on_min()
    out: dict[str, float | None] = {}
    for eid, mapped in frames.items():
        ns = {
            "mapped": mapped.sort_index(),
            "max_gap_s": max_gap_s,
            "fan_on_min": fan_on_min,
            "zone_t_lo": zone_lo,
            "zone_t_hi": zone_hi,
            "runtime": runtime,
        }
        _exec_metric_snippet(rule_id, ns)
        out[eid] = ns.get(pk)
    return out
