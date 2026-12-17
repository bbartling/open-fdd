"""Notebook-facing SQL and pandas sources: reviewable blocks for markdown cells, not runtime execution."""
from __future__ import annotations

import ast
import inspect
import re
from functools import lru_cache
from types import ModuleType

from open_fdd.notebook import _data
from open_fdd.notebook.render import _strip_authored_boilerplate

_INCLUDE = re.compile(r"\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_ISSUE_REF = re.compile(r"\(#\d+\)")
_HASH_ISSUE = re.compile(r"(?<!\w)#(\d{3,})\b")
_SYNTH_LINE = re.compile(r"^\s*--.*Synth-\d+", re.M)
_TEST_NOTE = re.compile(r"^\s*#.*\bSynth-\d+.*$", re.M)
SQL_DISPLAY_MAX_LINES = 40
_TRUNC_SUFFIX = "\n-- ... remainder in [DataFusion appendix](#datafusion-appendix) (this block is truncated for reading).\n"


def sanitize_shown_source(text: str) -> str:
    """Drop issue numbers and synthetic test-case notes from code shown in notebooks."""
    if not text:
        return text
    out = _ISSUE_REF.sub("", text)
    out = _HASH_ISSUE.sub("", out)
    out = _SYNTH_LINE.sub("", out)
    out = _TEST_NOTE.sub("", out)
    # collapse runs of blank lines left by removed comment lines
    return re.sub(r"\n{3,}", "\n\n", out).strip("\n") + ("\n" if text.endswith("\n") else "")


def truncate_sql_display(sql: str, *, max_lines: int = SQL_DISPLAY_MAX_LINES) -> tuple[str, bool]:
    """Shorten long SQL for the notebook body; return ``(text, truncated)``."""
    sql = sql.rstrip("\n")
    lines = sql.splitlines()
    if len(lines) <= max_lines:
        return sql + ("\n" if sql else ""), False
    head = "\n".join(lines[:max_lines])
    return head + _TRUNC_SUFFIX, True


def sql_template_block(rule_id: str, *, display: bool = True) -> tuple[str, bool]:
    """Authored rule SQL (``{{> fragment}}`` includes intact). When ``display``, may truncate for the notebook body."""
    full = sanitize_shown_source(_strip_authored_boilerplate(_data.authored_rule_sql(rule_id)))
    if not display:
        return full, False
    return truncate_sql_display(full)


def datafusion_rule_sql_block(rule_id: str, *, display: bool = True) -> tuple[str, bool]:
    """Pack SQL as DataFusion executes it (parity rewrites when ``open_fdd.parity.datafusion_sql`` is installed)."""
    from open_fdd.notebook.render import render_sql

    sql = render_sql(rule_id) or ""
    try:
        from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion

        sql = prepare_rule_sql_for_datafusion(sql)
    except ImportError:
        pass
    full = sanitize_shown_source(sql)
    if not display:
        return full, False
    return truncate_sql_display(full)


def datafusion_analytics_sql_block(name: str, *, display: bool = True) -> tuple[str, bool]:
    """Analytics query text prepared for DataFusion when the parity layer provides a rewriter."""
    sql = _data.analytics_sql(name)
    try:
        from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion

        sql = prepare_rule_sql_for_datafusion(sql)
    except ImportError:
        pass
    full = sanitize_shown_source(sql)
    if not display:
        return full, False
    return truncate_sql_display(full)


def collect_datafusion_appendix(rule_ids: list[str]) -> list[tuple[str, str]]:
    """Full DataFusion-prepared SQL for rules whose display block was truncated."""
    out: list[tuple[str, str]] = []
    for rid in rule_ids:
        _, truncated = datafusion_rule_sql_block(rid, display=True)
        if truncated:
            full, _ = datafusion_rule_sql_block(rid, display=False)
            out.append((rid, full))
    return out


def collect_authored_sql_appendix(rule_ids: list[str]) -> list[tuple[str, str]]:
    """Full authored SQL templates whose notebook display block was truncated."""
    out: list[tuple[str, str]] = []
    for rid in rule_ids:
        _, truncated = sql_template_block(rid, display=True)
        if truncated:
            full, _ = sql_template_block(rid, display=False)
            out.append((rid, full))
    return out


def fragment_names_in_sql(text: str) -> list[str]:
    return _INCLUDE.findall(text)


@lru_cache(maxsize=1)
def _fragment_bodies() -> dict[str, str]:
    return _data.load("sql_fragments.json")["fragments"]


def fragment_block(name: str) -> str:
    body = _fragment_bodies().get(name)
    if body is None:
        raise KeyError(f"unknown SQL fragment {name!r}")
    return sanitize_shown_source(body.rstrip("\n") + "\n")


def collect_fragment_names(rule_ids: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for rid in rule_ids:
        for name in fragment_names_in_sql(_data.authored_rule_sql(rid)):
            if name not in seen:
                seen.add(name)
                ordered.append(name)
    return ordered


@lru_cache(maxsize=1)
def _cookbook_shared_names() -> frozenset[str]:
    """Top-of-file helpers in ``cookbook_catalog`` (before the rule dataclasses)."""
    import open_fdd.rules.cookbook_catalog as mod

    path = inspect.getfile(mod)
    lines = path and open(path, encoding="utf-8-sig").read().splitlines()
    if not lines:
        return frozenset()
    cut = next((i for i, ln in enumerate(lines) if ln.startswith("@dataclass")), len(lines))
    head = "\n".join(lines[:cut])
    names: set[str] = set()
    for node in ast.walk(ast.parse(head)):
        if isinstance(node, ast.FunctionDef):
            names.add(node.name)
    return frozenset(names)


def _resolve_pandas_callable(rule_id: str):
    from open_fdd.notebook.rules import PANDAS_OVERRIDE, Rule

    r = Rule(rule_id)
    return r.pandas, r.pandas_name


def _module_defs(mod: ModuleType) -> dict[str, ast.FunctionDef]:
    src = inspect.getsource(mod)
    tree = ast.parse(src)
    return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}


def _called_names(func_def: ast.FunctionDef) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(func_def):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name):
                names.add(fn.id)
            elif isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id == "pd":
                continue
    return names


def _source_of(mod: ModuleType, name: str) -> str:
    return inspect.getsource(getattr(mod, name)).rstrip("\n")


def pandas_notebook_block(rule_id: str) -> tuple[str | None, set[str]]:
    """Pandas algorithm for one rule: rule-specific defs inlined, shared helper names referenced for the appendix."""
    fn, qual = _resolve_pandas_callable(rule_id)
    if fn is None:
        return None, set()
    mod = inspect.getmodule(fn)
    if mod is None:
        return sanitize_shown_source(inspect.getsource(fn).rstrip("\n") + "\n"), set()

    shared = _cookbook_shared_names()
    defs = _module_defs(mod)
    root = fn.__name__
    if root not in defs:
        return sanitize_shown_source(inspect.getsource(fn).rstrip("\n") + "\n"), set()

    # Rule-local helpers: transitive closure of callees defined in-module, excluding shared appendix names.
    local: set[str] = set()
    stack = [root]
    while stack:
        name = stack.pop()
        if name in local or name not in defs:
            continue
        local.add(name)
        for callee in _called_names(defs[name]):
            if callee in defs and callee not in shared:
                stack.append(callee)

    shared_used = {n for n in local if n in shared}
    local_rule = [n for n in sorted(local - shared_used) if n in defs]
    # Show the main compute last; helpers above it in the block (helpers first is easier to read top-down).
    ordered = [n for n in local_rule if n != root] + [root]
    parts = [_source_of(mod, n) for n in ordered]
    block = sanitize_shown_source("\n\n".join(parts) + "\n")
    # Also record shared helpers called directly from the rule closure (including via names only used in locals).
    refs: set[str] = set(shared_used)
    for name in local:
        for callee in _called_names(defs[name]):
            if callee in shared:
                refs.add(callee)
    return block, refs


def pandas_appendix_blocks(names: set[str]) -> list[tuple[str, str]]:
    """Shared pandas helpers (name, sanitized source) in stable order."""
    import open_fdd.rules.cookbook_catalog as mod

    shared = _cookbook_shared_names()
    out: list[tuple[str, str]] = []
    for name in sorted(names):
        if name not in shared or not hasattr(mod, name):
            continue
        out.append((name, sanitize_shown_source(_source_of(mod, name) + "\n")))
    return out
