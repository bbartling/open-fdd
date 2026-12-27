"""Render a rule's SQL with tuning values, from the pack's own templates (no checkout, no PostgreSQL).

``open_fdd/data/pack-postgres.json`` carries every rule as a template (``rule_tuning_templates``) next to the SQL rendered at
the shipped defaults. :func:`render_sql` fills the template the way ``sql/fdd/render_rule.py`` does: numeric placeholders from the
tuning defaults, the overrides the caller names, and the values derived from them (row counts from seconds and the poll step).
With no overrides it returns the shipped SQL byte for byte (``tests/test_notebooks.py`` checks every rule). The per-role limit
sweeps (``SV-RANGE``, ``SV-SPIKE``, ``SV-FLATLINE``, ``SV-RATE``) take no ``tuning=``; ``SV-STALE`` accepts ``stale_after_hours`` only.
"""
from __future__ import annotations

import importlib.util
import math
import re
from functools import lru_cache
from pathlib import Path

from open_fdd.notebook import _data


@lru_cache(maxsize=1)
def _sql_include_scan():
    """Load the scanner without importing ``open_fdd.rules`` (pandas cookbook registry)."""
    path = Path(__file__).resolve().parents[1] / "rules" / "sql_include_scan.py"
    spec = importlib.util.spec_from_file_location("open_fdd_sql_include_scan", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

_PLACEHOLDER = re.compile(r"\{\{([A-Z_0-9]+)\}\}")
_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MAX_INCLUDE_DEPTH = 32
_BOILER_HEADS = ("PostgreSQL adaptation", "Inputs must be scoped", "Render numeric template")


def _fmt(value) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def _fmt_algo(value) -> str:
    """Notebook algorithm view: always float literals (avoids ``1 >= 0.5`` gate noise)."""
    return repr(float(value))


def _fmt_algo_named(key: str, value) -> str:
    return f"{_fmt_algo(value)} /* {key} */"


def tunable(rule_id: str) -> bool:
    """False for sensor sweeps whose limits are per-role, except SV-STALE (``stale_after_hours`` only)."""
    from open_fdd.rules.sensor_sweep_catalog import ASSESSABLE_ROLES_BY_SWEEP

    if rule_id == "SV-STALE":
        return True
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


def _fragments() -> dict[str, str]:
    return _data.load("sql_fragments.json")["fragments"]


def _expand_packaged_fragment(name: str, rule_id: str, active: frozenset[str], fragments: dict[str, str]) -> str:
    if name in active:
        chain = " -> ".join((*active, name))
        raise ValueError(f"circular include ({chain}) for {rule_id}")
    if len(active) >= _MAX_INCLUDE_DEPTH:
        raise ValueError(f"too many include expansion passes for {rule_id}")
    body = fragments.get(name)
    if body is None:
        raise ValueError(f"unknown fragment {name!r} for {rule_id}")
    return _expand_includes(body.rstrip("\n"), rule_id, active | {name}, fragments)


def _expand_includes(
    text: str,
    rule_id: str,
    active: frozenset[str] | None = None,
    fragments: dict[str, str] | None = None,
) -> str:
    """Inline every structural ``{{> fragment}}`` using packaged fragment bodies (same scanner as render_rule.py)."""
    active = active if active is not None else frozenset()
    fragments = fragments if fragments is not None else _fragments()
    scan = _sql_include_scan()
    parts, pos = [], 0
    for match in scan.structural_include_markers(text):
        parts.append(text[pos : match.start()])
        marker = match.group(0)
        name = scan.include_name(marker)
        if not _INCLUDE_NAME_RE.fullmatch(name):
            raise ValueError(f"malformed include {marker!r} in {rule_id}")
        parts.append(_expand_packaged_fragment(name, rule_id, active, fragments))
        pos = match.end()
    parts.append(text[pos:])
    result = "".join(parts)
    err = scan.leftover_structural_include_error(result, rule_id)
    if err:
        raise ValueError(err)
    return result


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


def _apply_placeholders(text: str, values: dict, rule_id: str, *, strict: bool = True, fmt=_fmt) -> str:
    def fill(match):
        key = match.group(1)
        if key not in values:
            if strict:
                raise ValueError(f"unresolved placeholder {key!r} in {rule_id}")
            return match.group(0)
        return fmt(values[key])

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


def _pretty_or_expression(frag: str) -> str:
    if " OR " not in frag or len(frag) < 240:
        return frag
    return "(\n      " + "\n      OR ".join(frag.split(" OR ")) + "\n    )"


def _sweep_band_placeholders(rule_id: str, text: str) -> str:
    bands = _data.load("sensor_sweep_band_sql.json")["rules"].get(rule_id)
    if not bands:
        return text
    for key, frag in bands.items():
        text = text.replace("{{" + key + "}}", _pretty_or_expression(frag))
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
    if rule_id == "SV-RATE":
        values["SWEEP_SEGMENT_GAP_SECONDS"] = round(float(values.get("MAX_GAP_HOURS", 1)) * 3600)
    elif rule_id in ("SV-RANGE", "SV-SPIKE"):
        values["SWEEP_SEGMENT_GAP_SECONDS"] = values.get("MAX_SILENCE_SECONDS", 1800)
    return values


def _apply_algo_placeholders(text: str, values: dict, rule_id: str, *, strict: bool = True) -> str:
    def fill(match):
        key = match.group(1)
        if key not in values:
            if strict:
                raise ValueError(f"unresolved placeholder {key!r} in {rule_id}")
            return match.group(0)
        return _fmt_algo_named(key, values[key])

    return _PLACEHOLDER.sub(fill, text)


def _wrap_assessable_roles_in_list(sql: str, rule_id: str) -> str:
    """Break long ``IN ('a', 'b', ...)`` role lists across lines for readers."""
    roles = _assessable_roles_sql(rule_id)
    if roles.count(",") < 8:
        return sql
    parts = [r.strip() for r in roles.split(",")]
    wrapped = ",\n      ".join(parts)
    return sql.replace(roles, "\n      " + wrapped)


_SCALE_ONE_RE = re.compile(r" \* 1(?:\.0)? /\* (RANGE_SCALE_[A-Z_]+) \*/")

# Textbook fault rules: notebook algorithm_sql shows short authored SQL (includes visible).
TEXTBOOK_ALGORITHM_AUTHORED_RULES = frozenset(
    {
        "ECON-1",
        "FC7",
        "CHW-1",
        "FC1",
        "FC2",
        "FC3",
        "FC4",
        "FC5",
        "FC6",
        "FC8",
        "FC9",
        "FC10",
        "FC11",
        "FC12",
        "FC13-SAT-HIGH",
        "FC14",
        "FC15",
        "FCU-SENSOR-NULL",
        "FCU-HTG-COIL",
        "FCU-CLG-COIL",
        "FCU-VALVE-PASS-HTG",
        "FCU-VALVE-PASS-CLG",
        "FCU-DAMPER-POS",
        "FCU-CO2-DAMPER",
        "FCU-DEADBAND",
        "FCU-MODE-CYCLE",
    }
)


def _drop_unit_scale_noise(text: str) -> str:
    """When a range scale is 1, omit the redundant ``* 1.0`` multiplier in the algorithm view."""
    return _SCALE_ONE_RE.sub(r" /* \1 */", text)


def _fill_required_roles(rule_id: str, text: str) -> str:
    """The registry predicates of the shared skip and hold steps."""
    for key, table in (("REQUIRED_ROLES_ALL_NULL", "rules"), ("REQUIRED_ROLES_KNOWN", "known")):
        marker = "{{" + key + "}}"
        if marker in text:
            text = text.replace(marker, _data.load("rule_skip_predicates.json")[table].get(rule_id, ""))
    return text


def algorithm_sql(rule_id: str, tuning: dict | None = None, poll_seconds: float = 300.0) -> str:
    """Algorithm SQL for notebooks: expanded for most rules; short authored includes for textbook pilots."""
    raw = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    if rule_id in TEXTBOOK_ALGORITHM_AUTHORED_RULES:
        return raw.rstrip("\n") + "\n"
    expanded = _expand_includes(raw, rule_id)
    if tunable(rule_id):
        values = _placeholder_values(rule_id, tuning, poll_seconds)
        text = expanded
        text = _fill_required_roles(rule_id, text)
        if rule_id == "SV-STALE" and "{{ASSESSABLE_ROLES}}" in text:
            text = text.replace("{{ASSESSABLE_ROLES}}", _assessable_roles_sql(rule_id))
            text = _wrap_assessable_roles_in_list(text, rule_id)
        text = _apply_algo_placeholders(text, values, rule_id, strict=True)
    else:
        values = _sweep_placeholder_values(rule_id, poll_seconds)
        text = expanded
        if "{{ASSESSABLE_ROLES}}" in text:
            text = text.replace("{{ASSESSABLE_ROLES}}", _assessable_roles_sql(rule_id))
            text = _wrap_assessable_roles_in_list(text, rule_id)
        text = _sweep_band_placeholders(rule_id, text)
        present_keys = {m.group(1) for m in _PLACEHOLDER.finditer(text)}
        fill = {k: v for k, v in values.items() if k in present_keys}
        text = _apply_algo_placeholders(text, fill, rule_id, strict=False)
        leftover = {m.group(1) for m in _PLACEHOLDER.finditer(text)}
        if leftover:
            raise ValueError(f"unresolved placeholders in {rule_id} algorithm view: {sorted(leftover)}")
    text = _drop_unit_scale_noise(text)
    return text.rstrip("\n") + "\n"


def _fill(rule_id: str, tuning: dict, which: str = "sql", poll_seconds: float = 300.0) -> str:
    """The template of ``rule_id`` filled with ``tuning`` (also with an empty one: it then equals the shipped SQL)."""
    tpl = _data.pack()["rule_tuning_templates"]
    rule = tpl["rules"][rule_id]
    values = _placeholder_values(rule_id, tuning, poll_seconds)
    return _apply_placeholders(rule[which] or "", values, rule_id)
