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
    from open_fdd.rules.sensor_sweep_catalog import ASSESSABLE_ROLES_BY_SWEEP

    if rule_id in ASSESSABLE_ROLES_BY_SWEEP:
        return False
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


def _assessable_roles_sql(rule_id: str) -> str:
    from open_fdd.rules.sensor_sweep_catalog import ASSESSABLE_ROLES_BY_SWEEP

    roles = ASSESSABLE_ROLES_BY_SWEEP[rule_id]
    return ", ".join("'" + role.replace("'", "''") + "'" for role in roles)


def _sweep_band_placeholders(rule_id: str, text: str) -> str:
    """Fill SV-* band/limit placeholders the pack expands via render_rule (readability for notebooks)."""
    if "{{" not in text or rule_id not in ("SV-RANGE", "SV-SPIKE", "SV-FLATLINE", "SV-RATE", "SV-STALE"):
        return text
    import json
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import importlib.util

    from open_fdd.rules.sensor_sweep_catalog import load_role_limits

    spec = importlib.util.spec_from_file_location("render_rule", root / "sql/fdd/render_rule.py")
    render_rule = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(render_rule)

    tuning = json.loads((root / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))
    rule = next(r for r in tuning["rules"] if r["rule_id"] == rule_id)
    role_map = json.loads((root / "sql/fdd/role_map.json").read_text(encoding="utf-8"))
    inverse = {name: role for role, name in role_map.items()}
    names = json.loads((root / "open_fdd/data/sensor_sweep_roles.json").read_text(encoding="utf-8"))[rule_id]
    limits = load_role_limits()
    for key, frag in render_rule._sweep_fragments(rule, limits, inverse, set(names)).items():  # noqa: SLF001
        text = text.replace("{{" + key + "}}", frag)
    return text


def _collapse_include_preamble(text: str) -> str:
    """``WITH {{> frag}},`` becomes a preamble comment plus the next CTE (valid SQL for readers)."""
    text = re.sub(
        r"WITH\s*\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\},",
        r"WITH\n-- include: \1\n",
        text,
        count=1,
    )
    text = _INCLUDE.sub(lambda m: f"-- include: {m.group(1)}", text)
    return text


def _sweep_placeholder_values(rule_id: str, poll_seconds: float = 300.0) -> dict:
    tpl = _data.pack()["rule_tuning_templates"]
    rule_tpl = tpl["rules"][rule_id]
    values = dict(tpl["runtime_defaults"])
    values.update(rule_tpl.get("internal") or {})
    cat = _data.tuning().get(rule_id) or {}
    for key, val in (cat.get("internal_constants") or {}).items():
        values[key] = val
    for spec in (cat.get("parameters") or {}).values():
        ph = spec.get("sql_placeholder")
        if ph:
            values[ph] = spec["default"]
    values["POLL_SECONDS"] = poll_seconds
    if "CONFIRM_SECONDS" in values:
        values["CONFIRM_ROWS"] = max(1, math.ceil(values["CONFIRM_SECONDS"] / poll_seconds))
    for key, value in list(values.items()):
        if key.endswith("_HOURS") and value and float(value) > 0:
            prefix = key[:-6]
            values[prefix + "_SECONDS"] = round(float(value) * 3600)
    return values


def algorithm_sql(rule_id: str, tuning: dict | None = None, poll_seconds: float = 300.0) -> str:
    """Authored rule SQL for readers: defaults filled, each ``{{> fragment}}`` is a one-line comment."""
    raw = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    text = _collapse_include_preamble(raw)
    if tuning:
        tunable(rule_id)  # validate keys early
    if tunable(rule_id):
        values = _placeholder_values(rule_id, tuning, poll_seconds)
        text = _apply_placeholders(text, values, rule_id)
    else:
        values = _sweep_placeholder_values(rule_id, poll_seconds)
        if "{{ASSESSABLE_ROLES}}" in text:
            text = text.replace("{{ASSESSABLE_ROLES}}", _assessable_roles_sql(rule_id))
        text = _sweep_band_placeholders(rule_id, text)
        present = {k: v for k, v in values.items() if "{{" + k + "}}" in text}
        text = _apply_placeholders(text, present, rule_id, strict=False)
    return text + "\n"


def _fill(rule_id: str, tuning: dict, which: str = "sql", poll_seconds: float = 300.0) -> str:
    """The template of ``rule_id`` filled with ``tuning`` (also with an empty one: it then equals the shipped SQL)."""
    tpl = _data.pack()["rule_tuning_templates"]
    rule = tpl["rules"][rule_id]
    values = _placeholder_values(rule_id, tuning, poll_seconds)
    return _apply_placeholders(rule[which] or "", values, rule_id)
