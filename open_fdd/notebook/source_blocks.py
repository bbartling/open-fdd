"""Notebook-facing SQL and pandas sources: reviewable blocks for markdown cells, not runtime execution."""
from __future__ import annotations

import ast
import inspect
import json
import re
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from open_fdd.notebook import _data
from open_fdd.notebook.render import _strip_authored_boilerplate

_INCLUDE = re.compile(r"\{\{>\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_ISSUE_REF = re.compile(r"\(#\d+\)")
_ISSUE_LEAD = re.compile(r"\(#\d+[;,:]\s*")
_HASH_ISSUE = re.compile(r"(?<!\w)#(\d{3,})\b")
_SYNTH_LINE = re.compile(r"^\s*--.*Synth-\d+", re.M)
_TEST_NOTE = re.compile(r"^\s*#.*\bSynth-\d+.*$", re.M)
_ISSUE_COMMA = re.compile(r"\(\s*issue\s*,\s*", re.IGNORECASE)
_ISSUE_ARCHIVED = re.compile(r"\bissue\s*,\s*archived\b", re.IGNORECASE)

DISPLAY_MAX_LINES = 40
AUTHORED_INLINE_MIN = 10
AUTHORED_INLINE_MAX = 20


def sanitize_shown_source(text: str) -> str:
    """Drop issue numbers and synthetic test-case notes from code shown in notebooks."""
    if not text:
        return text
    out = _ISSUE_REF.sub("", text)
    out = _ISSUE_LEAD.sub("(", out)
    out = _HASH_ISSUE.sub("", out)
    out = _ISSUE_COMMA.sub("(", out)
    out = _ISSUE_ARCHIVED.sub("archived", out)
    out = _SYNTH_LINE.sub("", out)
    out = _TEST_NOTE.sub("", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip("\n")
    return out + ("\n" if text.endswith("\n") else "")


def _line_count(text: str) -> int:
    return len(text.splitlines()) if text else 0


def _fdd_authored_physical_lines(rule_id: str) -> int:
    """Same counter as ``scripts/check_authored_sql_lines.py::authored_line_count`` (file lines, headers included)."""
    return len(_data.authored_rule_sql(rule_id).splitlines())


def _analytics_authored_physical_lines(name: str) -> int:
    return len(_data.analytics_sql(name).splitlines())


@lru_cache(maxsize=1)
def _authored_manifest() -> dict:
    """``sql/authored_sql_manifest.json`` (repo checkout; notebook generation runs on this tree)."""
    path = Path(__file__).resolve().parents[2] / "sql" / "authored_sql_manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def fault_authored_inline(rule_id: str) -> bool:
    """Primary notebook SQL shows the full authored template (10–20 physical lines per CI inventory)."""
    mf = _authored_manifest()["fdd"]
    if rule_id in mf.get("pending_lines", {}) or rule_id in mf.get("pending_structure", {}):
        return False
    n = _fdd_authored_physical_lines(rule_id)
    return AUTHORED_INLINE_MIN <= n <= AUTHORED_INLINE_MAX


def analytics_authored_inline(name: str) -> bool:
    mf = _authored_manifest()["analytics"]
    if name in mf.get("pending_lines", {}) or name in mf.get("pending_structure", {}):
        return False
    n = _analytics_authored_physical_lines(name)
    return AUTHORED_INLINE_MIN <= n <= AUTHORED_INLINE_MAX


def pending_authored_line_count_fdd(rule_id: str) -> int:
    mf = _authored_manifest()["fdd"]
    if rule_id in mf.get("pending_lines", {}):
        return int(mf["pending_lines"][rule_id])
    return _fdd_authored_physical_lines(rule_id)


def pending_authored_line_count_analytics(name: str) -> int:
    mf = _authored_manifest()["analytics"]
    if name in mf.get("pending_lines", {}):
        return int(mf["pending_lines"][name])
    return _analytics_authored_physical_lines(name)


def _authored_sql_template(rule_id: str) -> str:
    raw = _data.authored_rule_sql(rule_id)
    return sanitize_shown_source(_strip_authored_boilerplate(raw))


def _authored_sql_expanded(rule_id: str) -> str:
    from open_fdd.notebook.render import _expand_includes

    raw = _data.authored_rule_sql(rule_id)
    try:
        raw = _expand_includes(raw, rule_id)
    except ValueError:
        pass
    return sanitize_shown_source(_strip_authored_boilerplate(raw))


def sql_template_block(rule_id: str, *, display: bool = True) -> tuple[str, bool]:
    """Authored rule SQL body for tooling; ``appendix`` is True only when not shown inline in the notebook."""
    full = _authored_sql_template(rule_id)
    if fault_authored_inline(rule_id):
        return full + ("" if full.endswith("\n") else "\n"), False
    return full + ("" if full.endswith("\n") else "\n"), True


def _pack_sql_prepared_for_datafusion(rule_id: str) -> str:
    from open_fdd.notebook.render import render_sql
    from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion

    sql = render_sql(rule_id) or ""
    return prepare_rule_sql_for_datafusion(sql)


def datafusion_changed_lines(kind: str, computation_id: str) -> int:
    """How many lines of the expanded SQL are written differently for DataFusion (layout and comments aside)."""
    import difflib

    from open_fdd.notebook.render import render_sql

    if kind == "rule":
        shipped, prepared = render_sql(computation_id) or "", _pack_sql_prepared_for_datafusion(computation_id)
    else:
        from open_fdd.analytics.template_expand import expand_includes
        from open_fdd.notebook.analytics_df import adapt_duckdb_analytics_sql
        from open_fdd.parity.analytics_datafusion_sql import prepare_analytics_sql_for_datafusion

        shipped = expand_includes(_data.analytics_sql(computation_id), computation_id)
        prepared = prepare_analytics_sql_for_datafusion(adapt_duckdb_analytics_sql(shipped))
    flat = [[" ".join(ln.split()) for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("--")] for text in (shipped, prepared)]
    ops = difflib.SequenceMatcher(None, *flat, autojunk=False).get_opcodes()
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")


def datafusion_dialect_note(rule_id: str) -> str:
    from open_fdd.notebook.render import render_sql

    pack = (render_sql(rule_id) or "").strip()
    prepared = _pack_sql_prepared_for_datafusion(rule_id).strip()
    if pack == prepared:
        return ""
    return (
        "-- DataFusion parity rewrites (dialect scalars, precedence, EXISTS decorrelation) "
        "are applied before execution; authored fragments are unchanged.\n"
    )


def datafusion_rule_sql_full(rule_id: str) -> str:
    note = datafusion_dialect_note(rule_id)
    full = note + sanitize_shown_source(_pack_sql_prepared_for_datafusion(rule_id))
    return full + ("" if full.endswith("\n") else "\n")


def datafusion_rule_needs_appendix(rule_id: str) -> bool:
    return _line_count(datafusion_rule_sql_full(rule_id)) > DISPLAY_MAX_LINES


def datafusion_compare_python_example(rule_id: str) -> str:
    rid = rule_id.replace("\\", "\\\\").replace('"', '\\"')
    return (
        "```python\n"
        "from open_fdd.notebook.render import render_sql\n"
        "from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion\n\n"
        f'rule_id = "{rid}"\n'
        "duckdb_sql = render_sql(rule_id)\n"
        "datafusion_sql = prepare_rule_sql_for_datafusion(duckdb_sql)\n"
        "result = nb.rule(rule_id).compare(data)\n"
        "```"
    )


def datafusion_rule_sql_block(rule_id: str, *, display: bool = True) -> tuple[str, bool]:
    """Full prepared SQL and whether it belongs in the notebook appendix (not inline)."""
    del display
    return datafusion_rule_sql_full(rule_id), datafusion_rule_needs_appendix(rule_id)


def _analytics_sql_prepared_for_datafusion(name: str) -> str:
    from open_fdd.notebook.analytics_df import adapt_duckdb_analytics_sql
    from open_fdd.parity.analytics_datafusion_sql import prepare_analytics_sql_for_datafusion

    sql = sanitize_shown_source(_data.analytics_sql(name))
    return prepare_analytics_sql_for_datafusion(adapt_duckdb_analytics_sql(sql.strip())) + "\n"


def datafusion_analytics_sql_block(name: str, *, display: bool = True) -> tuple[str, bool]:
    full = _analytics_sql_prepared_for_datafusion(name)
    if _line_count(full) <= DISPLAY_MAX_LINES:
        return full + ("" if full.endswith("\n") else "\n"), False
    head = "\n".join(full.splitlines()[:DISPLAY_MAX_LINES]) + "\n-- … (truncated; full prepared SQL runs in compare)\n"
    return head, True


def analytics_datafusion_section_markdown(name: str) -> str:
    body, truncated = datafusion_analytics_sql_block(name)
    return (
        "#### DataFusion\n\n"
        "Same authored SQL template as DuckDB, then `prepare_analytics_sql_for_datafusion` "
        "(via `open_fdd.notebook.analytics_df.DataFusionAnalyticsConn.execute`) when `res.compare` runs.\n\n"
        f"```sql\n{body.rstrip()}\n```"
        + ("\n\n*Prepared SQL is longer than the inline cap; execution still uses the full text.*" if truncated else "")
    )


def _pending_authored_note(rule_id: str, *, kind: str) -> str:
    n = pending_authored_line_count_fdd(rule_id) if kind == "fdd" else pending_authored_line_count_analytics(rule_id)
    return (
        f"*Authored SQL for `{rule_id}` is queued for the textbook rollout ({n} lines in the authored file; "
        f"target {AUTHORED_INLINE_MIN}–{AUTHORED_INLINE_MAX}). "
        f"**Expanded SQL** after the parity run shows pack SQL ready for execution.*"
    )


def sql_section_markdown(rule_id: str, *, appendix_anchor: str = "") -> str:
    """Markdown for #### SQL: inline authored template when manifest-compliant; honest note otherwise."""
    if fault_authored_inline(rule_id):
        body = _authored_sql_template(rule_id)
        return f"#### SQL\n\n```sql\n{body.rstrip()}\n```"
    return f"#### SQL\n\n{_pending_authored_note(rule_id, kind='fdd')}"


def datafusion_preparation_markdown(example_rule_id: str) -> str:
    return (
        "## DataFusion preparation\n\n"
        "Authored SQL (in each rule) stays the reader-facing template. **Compare** runs DuckDB pack SQL, "
        "then `prepare_rule_sql_for_datafusion` before the DataFusion leg executes.\n\n"
        f"Example for the first rule in this notebook:\n\n{datafusion_compare_python_example(example_rule_id)}\n\n"
        "Each rule's **DataFusion** section repeats this pattern with that `rule_id`. "
        "Complete prepared statements are in [DataFusion appendix](#datafusion-appendix) when longer than the inline cap."
    )


def datafusion_section_markdown(rule_id: str, *, appendix_anchor: str, prep_anchor: str = "datafusion-preparation") -> str:
    links = [f"[Preparation](#{prep_anchor})"]
    if datafusion_rule_needs_appendix(rule_id):
        links.append(f"[Full prepared SQL (`{rule_id}`)](#{appendix_anchor})")
    return f"#### DataFusion\n\n" + " · ".join(links) + f"\n\n{datafusion_compare_python_example(rule_id)}"


def analytics_sql_section_markdown(name: str, *, appendix_anchor: str = "") -> str:
    if analytics_authored_inline(name):
        body = sanitize_shown_source(_data.analytics_sql(name))
        return f"#### SQL\n\n```sql\n{body.rstrip()}\n```"
    return f"#### SQL\n\n{_pending_authored_note(name, kind='analytics')}"


def count_fault_sql_primary_placeholders(rule_ids: list[str]) -> int:
    """Rules whose primary SQL section is still the legacy one-line appendix stub (target zero)."""
    needle = "open the appendix link above"
    n = 0
    for rid in rule_ids:
        md = sql_section_markdown(rid)
        if needle in md or "-- Authored SQL is " in md:
            n += 1
    return n


def collect_datafusion_appendix(rule_ids: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for rid in rule_ids:
        _, truncated = datafusion_rule_sql_block(rid)
        if not truncated:
            continue
        note = datafusion_dialect_note(rid)
        full = note + sanitize_shown_source(_pack_sql_prepared_for_datafusion(rid))
        out.append((rid, full + ("" if full.endswith("\n") else "\n")))
    return out


def collect_authored_sql_appendix(rule_ids: list[str]) -> list[tuple[str, str]]:
    """Deprecated: expanded pack SQL lives in the per-rule HTML appendix after ``compare``."""
    return []


def collect_analytics_sql_appendix(names: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for name in names:
        _, truncated = datafusion_analytics_sql_block(name)
        if truncated:
            out.append((name, sanitize_shown_source(_data.analytics_sql(name)) + "\n"))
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
    fn, qual = _resolve_pandas_callable(rule_id)
    if fn is None:
        from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

        if rule_id in METRIC_RULE_IDS:
            import open_fdd.notebook.metric_twins as mt

            fn = mt._reference_metric
            return sanitize_shown_source(inspect.getsource(fn).rstrip("\n") + "\n"), set()
        return None, set()
    mod = inspect.getmodule(fn)
    if mod is None:
        return sanitize_shown_source(inspect.getsource(fn).rstrip("\n") + "\n"), set()

    shared = _cookbook_shared_names()
    defs = _module_defs(mod)
    root = fn.__name__
    if root not in defs:
        return sanitize_shown_source(inspect.getsource(fn).rstrip("\n") + "\n"), set()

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
    ordered = [n for n in local_rule if n != root] + [root]
    parts = [_source_of(mod, n) for n in ordered]
    block = sanitize_shown_source("\n\n".join(parts) + "\n")
    refs: set[str] = set(shared_used)
    for name in local:
        for callee in _called_names(defs[name]):
            if callee in shared:
                refs.add(callee)
    return block, refs


def pandas_appendix_blocks(names: set[str]) -> list[tuple[str, str]]:
    import open_fdd.rules.cookbook_catalog as mod

    shared = _cookbook_shared_names()
    out: list[tuple[str, str]] = []
    for name in sorted(names):
        if name not in shared or not hasattr(mod, name):
            continue
        out.append((name, sanitize_shown_source(_source_of(mod, name) + "\n")))
    return out
