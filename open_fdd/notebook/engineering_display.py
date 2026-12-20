"""Reader-facing SQL and pandas blocks for engineering notebooks (no expanded pack SQL)."""
from __future__ import annotations

import importlib
import inspect
import re
from functools import lru_cache

from open_fdd.notebook import _data
from open_fdd.notebook.engineering_sql import (
    _fault_core_select,
    reader_economizer_metrics_sql,
    reader_zone_comfort_sql,
)
from open_fdd.notebook.render import (
    _apply_algo_placeholders,
    _assessable_roles_sql,
    _expand_includes,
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

_FORBIDDEN_MARKERS = re.compile(r"\{\{|\}\}")
_TRUNCATION = re.compile(r"\.\.\.|…|remainder in the appendix|-- …")

READER_MAX_LINES = AUTHORED_INLINE_MAX


def expanded_sql_help_markdown() -> str:
    return (
        "**Full rendered SQL** (fragments inlined, engine dialect) is available from the installed package: "
        "`nb.rule(\"RULE-ID\").sql` or `render_sql` in `open_fdd.notebook.render`. "
        "Pack bytes live under `open_fdd/data/pack-postgres.json` in a checkout."
    )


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
    """Standalone SELECT over a named prepared input relation (DuckDB-parseable)."""
    raw = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    expanded = _expand_includes(raw, rule_id)
    expanded = _fill_fault_placeholders(rule_id, expanded, poll_seconds)
    core = _fault_core_select(expanded, rule_id)
    out = sanitize_shown_source(core.rstrip("\n") + "\n")
    n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= READER_MAX_LINES):
        raise ValueError(f"{rule_id} reader SQL has {n} lines (want {AUTHORED_INLINE_MIN}–{READER_MAX_LINES})")
    return out


def reader_analytics_sql(name: str) -> str:
    if name == "economizer_metrics":
        out = reader_economizer_metrics_sql()
    elif name == "zone_comfort":
        out = reader_zone_comfort_sql()
    else:
        raise ValueError(f"no reader SQL for analytics {name}")
    out = sanitize_shown_source(out.rstrip("\n") + "\n")
    n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= READER_MAX_LINES):
        raise ValueError(f"{name} reader analytics SQL has {n} lines (want {AUTHORED_INLINE_MIN}–{READER_MAX_LINES})")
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
        excerpt = (
            "if damper_fb is not None:\n"
            "    mat_pred = sub['rat_f'] + (sub['damper_fb_pct'] / 100.0) * delta_or\n"
            "    sub['mat_resid_f'] = sub['mat_f'] - mat_pred\n"
            "resid = sub.loc[ident, 'mat_resid_f'].dropna()\n"
            "fan_hours = round(_mask_hours_from_index(fan_on.reindex(mapped.index).fillna(False)), 2)\n"
            "metrics_rows.append({\n"
            '    "equipment_id": eq_id,\n'
            '    "fan_on_hours": round(fan_hours, 2),\n'
            '    "median_mat_resid_f": round(float(resid.median()), 2) if len(resid) else np.nan,\n'
            '    "mat_resid_mae_f": round(float(resid.abs().mean()), 2) if len(resid) else np.nan,\n'
            "})"
        )
        out = sanitize_shown_source(excerpt.rstrip("\n") + "\n")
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


def _tol_ok(a, b, rel: float, absol: float) -> bool:
    from open_fdd.parity.analytics_leg import _null, _num

    x, y = _num(a), _num(b)
    if _null(x) or _null(y):
        return _null(x) == _null(y)
    if isinstance(x, float) and isinstance(y, float):
        return abs(x - y) <= max(rel * max(abs(x), abs(y)), absol)
    return x == y


def engineering_analytics_parity_table(res) -> "pd.DataFrame":
    """Per-key metric comparison across DuckDB SQL, pandas, and optional DataFusion."""
    import pandas as pd
    from open_fdd.notebook import datafusion as dfmod
    from open_fdd.parity import analytics_leg as leg

    cs = leg.CASES[res.name]
    rel, absol = cs.tol
    tol_label = f"rel {rel:g}, abs {absol:g}"
    keys = cs.key
    cols = cs.cols or [c for c in res.sql.columns if c in res.pandas.columns and c not in keys]
    sql = res.sql.sort_values(keys, kind="stable").reset_index(drop=True)
    pan = res.pandas.sort_values(keys, kind="stable").reset_index(drop=True)
    dff = (
        res.datafusion.sort_values(keys, kind="stable").reset_index(drop=True)
        if res.datafusion is not None
        else None
    )
    df_installed = dfmod.available()
    rows: list[dict] = []
    for i in range(max(len(sql), len(pan))):
        key_vals = {k: pan[k].iloc[i] if i < len(pan) else sql[k].iloc[i] for k in keys}
        for col in cols:
            sq = sql[col].iloc[i] if i < len(sql) and col in sql.columns else None
            pa = pan[col].iloc[i] if i < len(pan) and col in pan.columns else None
            du = dff[col].iloc[i] if dff is not None and i < len(dff) and col in dff.columns else None
            sp = _tol_ok(sq, pa, rel, absol)
            sd = _tol_ok(sq, du, rel, absol) if du is not None else None
            if not df_installed:
                df_status = "unavailable"
            elif du is None:
                df_status = "no rows"
            elif sd:
                df_status = "match"
            else:
                df_status = "mismatch"
            row_ok = sp and (df_status in ("match", "unavailable", "no rows"))
            rows.append(
                {
                    **{k: key_vals[k] for k in keys},
                    "metric": col,
                    "SQL (DuckDB)": sq,
                    "pandas": pa,
                    "delta_sql_pandas": (float(pa) - float(sq)) if sp is False and pa is not None and sq is not None else "",
                    "tolerance": tol_label,
                    "DataFusion": du if df_installed else "—",
                    "df_status": df_status,
                    "verdict": "MATCH" if row_ok else "MISMATCH",
                }
            )
    out = pd.DataFrame(rows)
    if not rows and res.verdict == "MATCH":
        rows.append({"metric": "(empty)", "verdict": "MATCH", "tolerance": tol_label})
        return pd.DataFrame(rows)
    return out


def economizer_interpretation_markdown(res) -> str:
    pan = res.pandas
    if pan.empty:
        return (
            "**Interpretation.** No economizer metrics on this dataset (no fan-on samples). "
            "[notebook catalog](../../README.md) · "
            "[analytics SQL cookbook](https://bbartling.github.io/open-fdd/rules/sql-cookbook.html)."
        )
    top = pan.sort_values("fan_on_hours", ascending=False).iloc[0]
    eq = top["equipment_id"]
    hrs = float(top["fan_on_hours"])
    med = top.get("median_mat_resid_f")
    med_s = f"{float(med):.2f} °F mixing residual (median)" if pd_notna(med) else "mixing residual not computed (no damper feedback)"
    return (
        f"**Interpretation.** On inject data, **{eq}** accumulates **{hrs:.1f} h** supply-fan-on time; "
        f"{med_s}. SQL, pandas, and DataFusion should agree on `fan_on_hours` and residual aggregates (verdict table). "
        "[notebook catalog](../../README.md) · "
        "[analytics SQL cookbook](https://bbartling.github.io/open-fdd/rules/sql-cookbook.html)."
    )


def pd_notna(x) -> bool:
    import math

    try:
        return x == x and not (isinstance(x, float) and math.isnan(x))
    except Exception:
        return False
