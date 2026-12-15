"""Render a rule's SQL with tuning values, from the pack's own templates (no checkout, no PostgreSQL).

``open_fdd/data/pack-postgres.json`` carries every rule as a template (``rule_tuning_templates``) next to the SQL rendered at
the shipped defaults. :func:`render_sql` fills the template the way ``sql/fdd/render_rule.py`` does: numeric placeholders from the
tuning defaults, the overrides the caller names, and the values derived from them (row counts from seconds and the poll step).
With no overrides it returns the shipped SQL byte for byte (``tests/test_notebooks.py`` checks every rule). The per-role limits
of the sensor sweeps (``SV-RANGE``, ``SV-SPIKE``, ``SV-FLATLINE``, ``SV-RATE``) are not templated here: they take no ``tuning=``.
"""
from __future__ import annotations

import math
import re

from open_fdd.notebook import _data

_PLACEHOLDER = re.compile(r"\{\{([A-Z_0-9]+)\}\}")
_INCLUDE = re.compile(r"\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_BOILER_HEADS = ("PostgreSQL adaptation", "Inputs must be scoped", "Render numeric template")


def _fmt(value) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def tunable(rule_id: str) -> bool:
    """False for the sensor sweeps, whose limits are per sensor role."""
    return "__OFDD_" not in _data.pack()["rule_tuning_templates"]["rules"][rule_id]["sql"]


def parameters(rule_id: str) -> dict:
    """The tuning parameters of a rule (key -> label, default, min, max, unit), from the tuning catalog."""
    return _data.tuning().get(rule_id, {}).get("parameters", {})


def render_sql(rule_id: str, tuning: dict | None = None, which: str = "sql", poll_seconds: float = 300.0) -> str:
    """The rule SQL (``which="sql"``) or its fault lane (``"timeline_sql"``) with ``tuning`` (catalog key -> SI value) applied."""
    if not tuning:
        return _data.pack()["rules"][rule_id][which] or ""
    return _fill(rule_id, tuning, which, poll_seconds)


def _placeholder_values(rule_id: str, tuning: dict | None, poll_seconds: float = 300.0) -> dict:
    """Numeric ``{{TOKEN}}`` replacements for one rule (shipped defaults plus ``tuning`` overrides)."""
    tpl = _data.pack()["rule_tuning_templates"]
    rule = tpl["rules"][rule_id]
    if not tunable(rule_id):
        raise ValueError(f"{rule_id}: the sensor sweeps take per-role limits, not tuning= (see the app's sensor limits)")
    controls = rule["controls"]
    cat = parameters(rule_id)
    overrides = dict(tuning or {})
    legacy = rule.get("legacy") or {}
    for old, new in (legacy.get("aliases") or {}).items():
        if old in overrides and old not in controls and new in controls:
            overrides.setdefault(new, overrides.pop(old))
    values = dict(tpl["runtime_defaults"])
    values.update(rule.get("internal") or {})
    chosen = {k: d["default"] for k, d in controls.items()}
    for key, value in overrides.items():
        if key not in controls:
            raise ValueError(f"unknown tuning key {key!r} for {rule_id}; keys: {', '.join(sorted(controls))} (confirm_min is minutes)")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
        d = controls[key]
        if not d["min"] <= value <= d["max"]:
            raise ValueError(f"{key}={value} is outside [{d['min']}, {d['max']}] ({cat.get(key, {}).get('unit', d.get('unit', ''))})")
        chosen[key] = value
    for key, d in controls.items():
        if key != "confirm_min":
            values[d["sql_placeholder"]] = chosen[key]
    if "mix_tol" in overrides:
        for key in ("eps_mat", "eps_oat", "eps_rat", "eps_sat", "eps_ccet", "eps_cclt", "eps_hcet", "eps_hclt"):
            if key not in overrides:
                values[key.upper()] = chosen["mix_tol"]
    if "supply_tol" in overrides and "eps_sat" not in overrides:
        values["EPS_SAT"] = chosen["supply_tol"]
    values["MODE_DELAY_MIN"] = max(values.get("MODE_DELAY_MIN", 0), values.get("STARTUP_DELAY_MIN", 0))
    values["POLL_SECONDS"] = poll_seconds
    values["CONFIRM_SECONDS"] = chosen["confirm_min"] * 60 if "confirm_min" in chosen else values.get("CONFIRM_SECONDS", 600)
    values["CONFIRM_ROWS"] = max(1, math.ceil(values["CONFIRM_SECONDS"] / poll_seconds))
    for key, value in list(values.items()):
        if key.endswith("_HOURS") and value > 0:
            prefix = key[:-6]
            values[prefix + "_SECONDS"] = round(value * 3600)
            rows = max(6 if prefix == "FIXED_FLOW" else 1, math.ceil(value * 3600 / poll_seconds))
            values[prefix + "_ROWS"] = rows
            values[prefix + "_ROWS_PRECEDING"] = rows - 1
            values[prefix + "_MIN_PERIODS"] = max(3, rows // 2)
    for prefix in ("MODE_DELAY", "STARTUP_DELAY"):
        rows = max(1, math.ceil(values.get(prefix + "_MIN", 0) * 60 / poll_seconds))
        values[prefix + "_ROWS"] = rows
        values[prefix + "_ROWS_PRECEDING"] = rows - 1
    if "WEB_CADENCE_SECONDS" in values and "WEB_ASOF_MARGIN_SECONDS" in values:
        values["WEB_ASOF_BOUND_SECONDS"] = round(values["WEB_CADENCE_SECONDS"] + values["WEB_ASOF_MARGIN_SECONDS"])
    return values


def _apply_placeholders(text: str, values: dict, rule_id: str, *, strict: bool = True) -> str:
    def fill(match):
        key = match.group(1)
        if key not in values:
            if strict:
                raise ValueError(f"unresolved placeholder {key} in {rule_id}")
            return match.group(0)
        return _fmt(values[key])

    return _PLACEHOLDER.sub(fill, text)


def _strip_authored_boilerplate(text: str) -> str:
    """Drop the two-line PostgreSQL pack header; keep the rule's own ``-- file.sql`` comment."""
    out = []
    for line in text.splitlines():
        st = line.strip()
        if st.startswith("--") and any(h in st for h in _BOILER_HEADS):
            continue
        out.append(line)
    return "\n".join(out).strip("\n")


def algorithm_sql(rule_id: str, tuning: dict | None = None, poll_seconds: float = 300.0) -> str:
    """Authored rule SQL for readers: defaults filled, each ``{{> fragment}}`` is a one-line comment."""
    raw = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    text = _INCLUDE.sub(lambda m: f"-- include: {m.group(1)}", raw)
    if tuning:
        tunable(rule_id)  # validate keys early
    if tunable(rule_id):
        values = _placeholder_values(rule_id, tuning, poll_seconds)
        text = _apply_placeholders(text, values, rule_id)
    else:
        tpl = _data.pack()["rule_tuning_templates"]
        values = dict(tpl["runtime_defaults"])
        values.update(tpl["rules"][rule_id].get("internal") or {})
        present = {k: v for k, v in values.items() if "{{" + k + "}}" in text}
        text = _apply_placeholders(text, present, rule_id, strict=False)
    return text + "\n"


def _fill(rule_id: str, tuning: dict, which: str = "sql", poll_seconds: float = 300.0) -> str:
    """The template of ``rule_id`` filled with ``tuning`` (also with an empty one: it then equals the shipped SQL)."""
    tpl = _data.pack()["rule_tuning_templates"]
    rule = tpl["rules"][rule_id]
    values = _placeholder_values(rule_id, tuning, poll_seconds)
    return _apply_placeholders(rule[which] or "", values, rule_id)
