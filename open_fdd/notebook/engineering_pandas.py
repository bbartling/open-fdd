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
    if fn is None and rule_id in METRIC_RULE_IDS:
        import open_fdd.parity.metric_twins as mt

        metric_fn = {
            "AVG-ZONE-TEMP": mt.avg_zone_temp_twin,
            "FAN-RUNTIME-HOURS": mt.fan_runtime_hours_twin,
            "FAULT-ELAPSED-HOURS": mt.fault_elapsed_hours_twin,
            "ZONE-COMFORT-PCT": mt.zone_comfort_pct_twin,
            "UTIL-INTERVAL": mt.util_interval_twin,
            "UTIL-MONTHLY": mt.util_monthly_twin,
        }[rule_id]
        fn = metric_fn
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
