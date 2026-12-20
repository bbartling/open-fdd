"""Reader-facing SQL and pandas blocks for engineering notebooks (no expanded pack SQL)."""
from __future__ import annotations

import importlib
import inspect
import re
from functools import lru_cache

from open_fdd.notebook import _data
from open_fdd.notebook.render import (
    _apply_algo_placeholders,
    _assessable_roles_sql,
    _placeholder_values,
    _strip_authored_boilerplate,
    _sweep_band_placeholders,
    _sweep_placeholder_values,
    tunable,
)
from open_fdd.notebook.source_blocks import (
    AUTHORED_INLINE_MAX,
    AUTHORED_INLINE_MIN,
    sanitize_shown_source,
)

_INCLUDE_LINE = re.compile(r"^\s*\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}\s*,?\s*$")
_INCLUDE_INLINE = re.compile(r"\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_FORBIDDEN_MARKERS = re.compile(r"\{\{|\}\}")
_TRUNCATION = re.compile(r"\.\.\.|…|remainder in the appendix|-- …")

READER_MAX_LINES = AUTHORED_INLINE_MAX


def expanded_sql_help_markdown() -> str:
    return (
        "**Full rendered SQL** (fragments inlined, engine dialect) is available from the installed package: "
        "`nb.rule(\"RULE-ID\").sql` or `render_sql` in `open_fdd.notebook.render`. "
        "Pack bytes live under `open_fdd/data/pack-postgres.json` in a checkout."
    )


def _replace_includes_with_comments(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        if _INCLUDE_LINE.match(line):
            name = _INCLUDE_LINE.match(line).group(1)
            lines.append(f"-- shared fragment: {name}")
        else:
            line = _INCLUDE_INLINE.sub(lambda m: f"-- shared fragment: {m.group(1)}", line)
            lines.append(line)
    return "\n".join(lines)


def _fill_fault_placeholders(rule_id: str, text: str, poll_seconds: float = 300.0) -> str:
    if tunable(rule_id):
        values = _placeholder_values(rule_id, None, poll_seconds)
        if "{{REQUIRED_ROLES_ALL_NULL}}" in text:
            pred = _data.load("rule_skip_predicates.json")["rules"].get(rule_id, "")
            text = text.replace("{{REQUIRED_ROLES_ALL_NULL}}", pred)
        if rule_id == "SV-STALE" and "{{ASSESSABLE_ROLES}}" in text:
            text = text.replace("{{ASSESSABLE_ROLES}}", _assessable_roles_sql(rule_id))
        return _apply_algo_placeholders(text, values, rule_id, strict=True)
    values = _sweep_placeholder_values(rule_id, poll_seconds)
    text = _sweep_band_placeholders(rule_id, text)
    if "{{ASSESSABLE_ROLES}}" in text:
        text = text.replace("{{ASSESSABLE_ROLES}}", _assessable_roles_sql(rule_id))
    present = {m.group(1) for m in re.finditer(r"\{\{([A-Z_0-9]+)\}\}", text)}
    fill = {k: v for k, v in values.items() if k in present}
    text = _apply_algo_placeholders(text, fill, rule_id, strict=False)
    leftover = {m.group(1) for m in re.finditer(r"\{\{([A-Z_0-9]+)\}\}", text)}
    if leftover:
        raise ValueError(f"unresolved placeholders in reader SQL for {rule_id}: {sorted(leftover)}")
    return text


def reader_fault_sql(rule_id: str, poll_seconds: float = 300.0) -> str:
    """Short authored SQL with numeric literals and named fragments (not bodies)."""
    raw = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    text = _replace_includes_with_comments(raw)
    text = _fill_fault_placeholders(rule_id, text, poll_seconds)
    out = sanitize_shown_source(text.rstrip("\n") + "\n")
    n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= READER_MAX_LINES):
        raise ValueError(f"{rule_id} reader SQL has {n} lines (want {AUTHORED_INLINE_MIN}–{READER_MAX_LINES})")
    return out


def _collapse_analytics_header(text: str) -> str:
    """Keep one purpose comment; drop duplicate header lines."""
    lines = text.splitlines()
    body: list[str] = []
    kept_header = False
    for line in lines:
        if line.startswith("--") and not kept_header and "WITH" not in line:
            body.append(line)
            kept_header = True
            continue
        if line.startswith("--") and kept_header and "WITH" not in "".join(body[-3:]):
            continue
        body.append(line)
    return "\n".join(body)


def reader_analytics_sql(name: str) -> str:
    raw = sanitize_shown_source(_data.analytics_sql(name))
    text = _replace_includes_with_comments(_collapse_analytics_header(raw))
    out = text.rstrip("\n") + "\n"
    n = len(out.splitlines())
    if n > READER_MAX_LINES:
        raise ValueError(f"{name} reader analytics SQL has {n} lines (max {READER_MAX_LINES})")
    return out


def _resolve_twin(name: str):
    from open_fdd.notebook.analytics import TWINS

    mod_name, qual = TWINS[name].split(":")
    fn_name = qual.rsplit(".", 1)[-1]
    return getattr(importlib.import_module(mod_name), fn_name)


@lru_cache(maxsize=128)
def reader_fault_pandas(rule_id: str) -> str:
    from open_fdd.notebook.rules import Rule

    rule = Rule(rule_id)
    fn = rule.pandas
    if fn is None:
        raise ValueError(f"{rule_id}: no pandas twin")
    src = inspect.getsource(fn)
    if rule_id == "SV-SPIKE":
        src = _extract_substring_block(src, "jumps = valid.diff()", "per_role[role] = role_mask", rule_id)
    out = sanitize_shown_source(src.rstrip("\n") + "\n")
    _enforce_reader_pandas(rule_id, out)
    return out


def _extract_substring_block(full: str, start: str, end: str, label: str) -> str:
    if start not in full or end not in full:
        raise ValueError(f"{label}: excerpt markers missing in pandas source")
    i = full.index(start)
    j = full.index(end, i) + len(end)
    chunk = full[full.rfind("\n", 0, i) + 1 : j]
    return chunk


def _enforce_reader_pandas(label: str, text: str) -> None:
    n = len(text.splitlines())
    if n > READER_MAX_LINES:
        raise ValueError(f"{label} reader pandas has {n} lines (max {READER_MAX_LINES})")


def reader_analytics_pandas(name: str) -> str:
    if name == "economizer_metrics":
        from open_fdd.notebook.analytics import _economizer_diagnostics_source, _economizer_metrics_inline

        block = _economizer_metrics_inline(_economizer_diagnostics_source())
        lines = block.splitlines()
        out = sanitize_shown_source("\n".join(lines[:12]).rstrip("\n") + "\n")
        _enforce_reader_pandas(name, out)
        return out
    fn = _resolve_twin(name)
    out = sanitize_shown_source(inspect.getsource(fn).rstrip("\n") + "\n")
    _enforce_reader_pandas(name, out)
    return out


def scan_reader_text(problems: list[str], text: str, *, where: str) -> None:
    if _FORBIDDEN_MARKERS.search(text):
        problems.append(f"{where}: template marker in reader content")
    if _TRUNCATION.search(text):
        problems.append(f"{where}: truncation marker in reader content")
    if "expanded sql" in text.lower() and "<details>" in text.lower():
        problems.append(f"{where}: expandable expanded SQL block")
    if re.search(r"\bissue\s*#\d+\b", text, re.I):
        problems.append(f"{where}: issue reference")
    if re.search(r"github\.com/.+/(pull|commit)/", text, re.I):
        problems.append(f"{where}: forbidden github link")


def reader_inputs_table_markdown(rule_id: str) -> str:
    from open_fdd import notebook as nb

    r = nb.rule(rule_id)
    rows = []
    for role in list(r.required_roles) + list(r.optional_roles)[:6]:
        scale = _data.role_scales().get(role, "")
        rows.append(f"| `{role}` | SI ({scale or 'see contract'}) |")
    head = "| Role | Unit / scale |\n|---|---|\n"
    return head + "\n".join(rows[:12])


def reader_inputs_analytics_markdown(name: str) -> str:
    return (
        "| Source | Notes |\n|---|---|\n"
        "| `fdd.point`, `fdd.input_sample` | Deterministic synthetic SI grid from `nb.dataset` |\n"
        f"| Query `{name}` | Portable analytics SQL in `sql/analytics/{name}.sql` |\n"
    )
