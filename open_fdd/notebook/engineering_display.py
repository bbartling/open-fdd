"""Reader-facing SQL and pandas blocks for engineering notebooks (no expanded pack SQL)."""
from __future__ import annotations

import ast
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

_FORBIDDEN_MARKERS = re.compile(r"\{\{>|\{\{[A-Z_0-9]+\}\}")
_TRUNCATION = re.compile(r"\.\.\.|…|remainder in the appendix|-- …")

READER_MAX_LINES = AUTHORED_INLINE_MAX
def _compress_reader_sql(text: str, label: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) <= READER_MAX_LINES:
        return text if text.endswith("\n") else text + "\n"
    # Prefer lines that carry the fault/metric definition.
    scored: list[tuple[int, str]] = []
    for ln in lines:
        score = 0
        if ln.lstrip().startswith("--"):
            score += 1
        if re.search(r"\b(SELECT|CASE|WHEN|SUM|AVG|COUNT|GROUP BY|FROM)\b", ln, re.I):
            score += 2
        if re.search(r"\b(fault|confirm|threshold|active_hours|covered_hours)\b", ln, re.I):
            score += 4
        scored.append((score, ln))
    scored.sort(key=lambda t: (-t[0], lines.index(t[1])))
    picked = sorted({t[1] for t in scored[:READER_MAX_LINES]}, key=lines.index)
    if len(picked) < AUTHORED_INLINE_MIN:
        raise ValueError(f"{label} reader SQL has {len(lines)} lines and cannot compress to {READER_MAX_LINES}")
    return "\n".join(picked) + "\n"


def expanded_sql_help_markdown(kind: str, computation_id: str) -> str:
    """Where the reader finds the shipped SQL of this one computation. ``kind`` is ``rule`` or ``analytics``."""
    shipped = {
        "rule": "The rule pack ships as `open_fdd/data/pack-postgres.json`.",
        "analytics": f"The query ships as `sql/analytics/{computation_id}.sql`.",
    }[kind]
    return f'**Full SQL** with its fragments inlined: `nb.{kind}("{computation_id}").sql`. {shipped}'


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
    from open_fdd.notebook.engineering_sql import reader_util_interval_sql, reader_util_monthly_sql

    from open_fdd.notebook.engineering_sql import assert_reader_sql_no_fillers

    if rule_id in ("UTIL-MONTHLY", "UTIL-INTERVAL"):
        raw_util = reader_util_monthly_sql() if rule_id == "UTIL-MONTHLY" else reader_util_interval_sql()
        out = sanitize_shown_source(raw_util.rstrip("\n") + "\n")
        assert_reader_sql_no_fillers(out, rule_id)
        return out
    if rule_id == "SV-RATE":
        from open_fdd.notebook.engineering_sql import reader_sv_rate_sql

        out = sanitize_shown_source(reader_sv_rate_sql().rstrip("\n") + "\n")
        assert_reader_sql_no_fillers(out, rule_id)
        return out
    if rule_id == "SV-STALE":
        from open_fdd.notebook.engineering_sql import reader_sv_stale_sql

        out = sanitize_shown_source(reader_sv_stale_sql().rstrip("\n") + "\n")
        assert_reader_sql_no_fillers(out, rule_id)
        return out
    tpl = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    tpl = re.sub(r"\{\{>\s*[^}]+\}\}", "-- named fragment inlined at compare time", tpl)
    tpl = _fill_fault_placeholders(rule_id, tpl, poll_seconds)
    if "{{" not in tpl:
        templ = sanitize_shown_source(tpl.rstrip("\n") + "\n")
        if AUTHORED_INLINE_MIN <= len(templ.splitlines()) <= READER_MAX_LINES:
            assert_reader_sql_no_fillers(templ, rule_id)
            try:
                from open_fdd.notebook.engineering_sql import duckdb_parse_reader_sql

                duckdb_parse_reader_sql(templ)
                return templ
            except Exception:
                pass
    raw = _strip_authored_boilerplate(_data.authored_rule_sql(rule_id))
    expanded = _expand_includes(raw, rule_id)
    expanded = _fill_fault_placeholders(rule_id, expanded, poll_seconds)
    core = _fault_core_select(expanded, rule_id)
    out = sanitize_shown_source(core.rstrip("\n") + "\n")
    n = len(out.splitlines())
    if n < AUTHORED_INLINE_MIN:
        prefix: list[str] = []
        for ln in _strip_authored_boilerplate(_data.authored_rule_sql(rule_id)).splitlines():
            if ln.strip().startswith("--"):
                prefix.append(ln.rstrip())
            elif ln.strip():
                break
        if prefix and not out.lstrip().startswith(prefix[0]):
            out = sanitize_shown_source("\n".join(prefix) + "\n" + out.rstrip() + "\n")
            n = len(out.splitlines())
    if n > READER_MAX_LINES:
        out = _compress_reader_sql(out, rule_id)
        n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= READER_MAX_LINES):
        raise ValueError(f"{rule_id} reader SQL has {n} lines (want {AUTHORED_INLINE_MIN}–{READER_MAX_LINES})")
    assert_reader_sql_no_fillers(out, rule_id)
    return out


def _substitute_analytics_placeholders(name: str, text: str) -> str:
    defaults = {
        "lo": "20.0",
        "hi": "24.0",
        "min_valid": "1",
        "threshold": "3.0",
        "flag_filter": "",
        "window": "7",
        "site": "'parity'",
    }

    def repl(m: re.Match) -> str:
        key = m.group(1)
        return defaults.get(key, "0")

    out = re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", repl, text)
    if "{{" in out:
        raise ValueError(f"unresolved template in analytics reader SQL for {name}")
    return out


def _reader_analytics_from_template(name: str) -> str:
    tpl = _data.analytics_sql(name).strip()
    lines: list[str] = [f"-- Analytics `{name}` (portable SQL; plumbing prepares core relations)."]
    for ln in tpl.splitlines():
        if "{{>" in ln:
            frag = re.search(r"\{\{>\s*(\w+)", ln)
            frag_name = frag.group(1) if frag else "fragment"
            stub = f"plumbing AS (SELECT 1 AS _ok /* stands in for `{frag_name}` */)"
            if re.match(r"(?i)^\s*WITH\s", ln):
                tail = ln.split("}}", 1)[-1].strip()
                if tail.startswith(","):
                    lines.append(f"WITH {stub}{tail}")
                elif tail:
                    lines.append(f"WITH {stub}, {tail}")
                else:
                    lines.append(f"WITH {stub},")
            else:
                lines.append(f"-- Fragment `{frag_name}` expanded at compare time from packaged analytics SQL.")
            continue
        lines.append(ln)
    text = re.sub(r"\),(?=\s*\n(?:--[^\n]*\n)*SELECT\b)", ")", "\n".join(lines))   # no comma after the last CTE
    body = _substitute_analytics_placeholders(name, text)
    while len(body.splitlines()) > READER_MAX_LINES and body.lstrip().startswith("--"):
        body = "\n".join(body.splitlines()[1:]) + "\n"
    return body + ("\n" if not body.endswith("\n") else "")


def reader_analytics_sql(name: str) -> str:
    from open_fdd.notebook.engineering_sql import (
        reader_mech_cooling_oat_bins_sql,
        reader_motor_weekly_runtime_sql,
    )

    if name == "economizer_metrics":
        out = reader_economizer_metrics_sql()
    elif name == "zone_comfort":
        out = reader_zone_comfort_sql()
    elif name == "mech_cooling_oat_bins":
        out = reader_mech_cooling_oat_bins_sql()
    elif name == "motor_weekly_runtime":
        out = reader_motor_weekly_runtime_sql()
    else:
        out = _reader_analytics_from_template(name)
    from open_fdd.notebook.engineering_sql import assert_reader_sql_no_fillers

    out = sanitize_shown_source(out.rstrip("\n") + "\n")
    n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= READER_MAX_LINES):
        raise ValueError(f"{name} reader analytics SQL has {n} lines (want {AUTHORED_INLINE_MIN}–{READER_MAX_LINES})")
    assert_reader_sql_no_fillers(out, name)
    return out


def _resolve_twin(name: str):
    from open_fdd.notebook.analytics import TWINS

    mod_name, qual = TWINS[name].split(":")
    fn_name = qual.rsplit(".", 1)[-1]
    return getattr(importlib.import_module(mod_name), fn_name)


@lru_cache(maxsize=128)
def reader_fault_pandas(rule_id: str) -> str:
    from open_fdd.notebook.engineering_pandas import fault_reader_pandas

    return fault_reader_pandas(rule_id)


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


def _strip_docstring(src: str) -> str:
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    if not tree.body or not isinstance(tree.body[0], ast.FunctionDef):
        return src
    fn = tree.body[0]
    if fn.body and isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant):
        if isinstance(fn.body[0].value.value, str):
            lines = src.splitlines()
            start = fn.body[0].lineno - 1
            end = fn.body[0].end_lineno or start + 1
            return "\n".join(lines[:start] + lines[end:]) + "\n"
    return src


def _fault_pandas_excerpt(src: str, rule_id: str) -> str:
    src = _strip_docstring(src)
    lines = [ln for ln in src.splitlines() if ln.strip() and not ln.strip().startswith('"""')]
    if not lines:
        raise ValueError(f"{rule_id}: empty pandas excerpt source")
    raw_i = next((i for i, ln in enumerate(lines) if re.search(r"\braw\s*=", ln)), None)
    if raw_i is None:
        raw_i = next((i for i, ln in enumerate(lines) if "return " in ln), 0)
    start = max(0, raw_i - 6)
    chunk = lines[start:]
    out_lines: list[str] = [lines[0]] if lines else []
    for ln in chunk:
        if ln in out_lines:
            continue
        out_lines.append(ln)
        if len(out_lines) >= READER_MAX_LINES:
            break
    if len(out_lines) < len(lines) and not any("return" in ln for ln in out_lines):
        for ln in reversed(lines):
            if "return" in ln:
                out_lines.append(ln)
                break
    out = sanitize_shown_source("\n".join(out_lines[:READER_MAX_LINES]) + "\n")
    if len(out.splitlines()) > READER_MAX_LINES:
        raise ValueError(f"{rule_id}: could not compress pandas excerpt to {READER_MAX_LINES} lines")
    return out


def reader_analytics_pandas(name: str) -> str:
    from open_fdd.notebook.engineering_pandas import analytics_reader_pandas

    return analytics_reader_pandas(name)


def scan_reader_text(problems: list[str], text: str, *, where: str) -> None:
    blocks = re.findall(r"```(?:sql|python)\n(.*?)```", text, flags=re.S)
    if not blocks:
        blocks = [text]
    for block in blocks:
        if _FORBIDDEN_MARKERS.search(block):
            problems.append(f"{where}: template marker in reader content")
            break
    for block in blocks:
        if _TRUNCATION.search(block):
            problems.append(f"{where}: truncation marker in reader content")
            break
    if "expanded sql" in text.lower() and "<details>" in text.lower():
        problems.append(f"{where}: expandable expanded SQL block")
    if re.search(r"\bissue\s*#\d+\b", text, re.I):
        problems.append(f"{where}: issue reference")
    if re.search(r"github\.com/.+/(pull|commit)/", text, re.I):
        problems.append(f"{where}: forbidden github link")
    for m in re.finditer(r"```python\n(.*?)```", text, flags=re.S):
        if "_reference_metric" in m.group(1) or "reference_metric_rule" in m.group(1):
            problems.append(f"{where}: metric wrapper in pandas reader fence")
            break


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


def _finite_numeric_delta(left, right) -> str | float:
    from open_fdd.parity.analytics_leg import _null, _num
    import math

    x, y = _num(left), _num(right)
    if _null(x) or _null(y):
        return ""
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return ""
    if not (math.isfinite(float(x)) and math.isfinite(float(y))):
        return ""
    return float(y) - float(x)


def _tol_ok(a, b, rel: float, absol: float) -> bool:
    from open_fdd.parity.analytics_leg import _null, _num

    x, y = _num(a), _num(b)
    if _null(x) or _null(y):
        return _null(x) == _null(y)
    if isinstance(x, float) and isinstance(y, float):
        return abs(x - y) <= max(rel * max(abs(x), abs(y)), absol)
    return x == y


def _frame_key_map(df: "pd.DataFrame | None", keys: list[str], *, lane: str) -> tuple[dict[tuple, "pd.Series"] | None, str | None]:
    import pandas as pd

    if df is None:
        return None, None
    if df.empty:
        return {}, None
    miss = [k for k in keys if k not in df.columns]
    if miss:
        return None, f"{lane} lacks key column(s) {miss}"
    if df.duplicated(subset=keys).any():
        return None, f"{lane} has duplicate key rows"
    out: dict[tuple, pd.Series] = {}
    for _, row in df.iterrows():
        out[tuple(row[k] for k in keys)] = row
    return out, None


def _lane_value(row: "pd.Series | None", col: str) -> tuple[object | None, str]:
    if row is None:
        return None, "missing_row"
    if col not in row.index:
        return None, "missing_column"
    return row[col], "present"


def engineering_analytics_parity_table(res) -> "pd.DataFrame":
    """Per-key metric comparison across DuckDB SQL, pandas, and DataFusion (key-aligned, three-way MATCH only)."""
    import pandas as pd
    from open_fdd.notebook import datafusion as dfmod
    from open_fdd.parity import analytics_leg as leg

    cs = leg.CASES[res.name]
    rel, absol = cs.tol
    tol_label = f"rel {rel:g}, abs {absol:g}"
    keys = cs.key
    cols = cs.cols or [c for c in res.sql.columns if c in res.pandas.columns and c not in keys]
    df_installed = dfmod.available()

    sql_map, err_sql = _frame_key_map(res.sql, keys, lane="SQL")
    pan_map, err_pan = _frame_key_map(res.pandas, keys, lane="pandas")
    df_map, err_df = _frame_key_map(res.datafusion, keys, lane="DataFusion")
    for err in (err_sql, err_pan, err_df):
        if err:
            return pd.DataFrame([{"metric": "(error)", "verdict": "MISMATCH", "lane_error": err}])

    sql_map = sql_map or {}
    pan_map = pan_map or {}
    df_map = df_map or {}
    all_keys = set(sql_map) | set(pan_map) | set(df_map)

    if not all_keys and res.sql.empty and res.pandas.empty:
        if not df_installed:
            return pd.DataFrame(
                [{"metric": "(empty)", "verdict": "MISMATCH", "df_status": "unavailable", "tolerance": tol_label}]
            )
        if res.datafusion is None:
            return pd.DataFrame(
                [{"metric": "(empty)", "verdict": "MISMATCH", "df_status": "missing_lane", "tolerance": tol_label}]
            )
        if res.datafusion.empty:
            return pd.DataFrame(
                [{"metric": "(empty)", "verdict": "MATCH", "df_status": "match", "tolerance": tol_label}]
            )
        return pd.DataFrame(
            [{"metric": "(empty)", "verdict": "MISMATCH", "df_status": "no_data", "tolerance": tol_label}]
        )

    rows: list[dict] = []
    if not cols and all_keys:
        sql_set, pan_set, df_set = set(sql_map), set(pan_map), set(df_map) if df_installed else set()
        for kt in sorted(all_keys, key=str):
            key_vals = dict(zip(keys, kt))
            st_s = "present" if kt in sql_set else "missing_row"
            st_p = "present" if kt in pan_set else "missing_row"
            st_d = "present" if kt in df_set else ("unavailable" if not df_installed else "missing_row")
            three_way = st_s == "present" and st_p == "present" and st_d == "present"
            rows.append(
                {
                    **key_vals,
                    "metric": "(flag)",
                    "SQL (DuckDB)": 1 if st_s == "present" else f"({st_s})",
                    "pandas": 1 if st_p == "present" else f"({st_p})",
                    "delta_sql_pandas": "",
                    "tolerance": tol_label,
                    "DataFusion": 1 if st_d == "present" else ("—" if not df_installed else f"({st_d})"),
                    "df_status": "match" if three_way else "mismatch",
                    "verdict": "MATCH" if three_way else "MISMATCH",
                }
            )
        summary_ok = sql_set == pan_set and (not df_installed or df_set == sql_set)
        rows.insert(
            0,
            {
                "metric": "(summary)",
                "verdict": "MATCH" if summary_ok else "MISMATCH",
                "df_status": "match" if summary_ok else "mismatch",
                "tolerance": tol_label,
                "SQL (DuckDB)": len(sql_set),
                "pandas": len(pan_set),
                "delta_sql_pandas": len(pan_set) - len(sql_set),
                "DataFusion": len(df_set) if df_installed else "—",
            },
        )
        return pd.DataFrame(rows[: min(len(rows), 25)])

    for kt in sorted(all_keys, key=str):
        key_vals = dict(zip(keys, kt))
        srow = sql_map.get(kt)
        prow = pan_map.get(kt)
        drow = df_map.get(kt) if df_installed else None
        for col in cols:
            sq, st_s = _lane_value(srow, col)
            pa, st_p = _lane_value(prow, col)
            du, st_d = _lane_value(drow, col) if df_installed else (None, "unavailable")

            sp = st_s == "present" and st_p == "present" and _tol_ok(sq, pa, rel, absol)
            if not df_installed:
                df_status = "unavailable"
            elif st_d == "missing_row":
                df_status = "missing_row"
            elif st_d == "missing_column":
                df_status = "missing_column"
            elif st_d == "unavailable":
                df_status = "unavailable"
            elif st_s != "present" or st_p != "present":
                df_status = "missing_peer"
            elif _tol_ok(sq, du, rel, absol) and _tol_ok(pa, du, rel, absol):
                df_status = "match"
            else:
                df_status = "mismatch"

            three_way = (
                df_installed
                and st_s == "present"
                and st_p == "present"
                and st_d == "present"
                and sp
                and _tol_ok(sq, du, rel, absol)
                and _tol_ok(pa, du, rel, absol)
            )
            rows.append(
                {
                    **key_vals,
                    "metric": col,
                    "SQL (DuckDB)": sq if st_s == "present" else f"({st_s})",
                    "pandas": pa if st_p == "present" else f"({st_p})",
                    "delta_sql_pandas": (
                        _finite_numeric_delta(sq, pa)
                        if st_s == "present" and st_p == "present" and not _tol_ok(sq, pa, rel, absol)
                        else ""
                    ),
                    "tolerance": tol_label,
                    "DataFusion": du if st_d == "present" else ("—" if not df_installed else f"({st_d})"),
                    "df_status": df_status,
                    "verdict": "MATCH" if three_way else "MISMATCH",
                }
            )
    if not rows:
        return pd.DataFrame(
            [{"metric": "(empty)", "verdict": "MISMATCH", "df_status": "no_rows", "tolerance": tol_label}]
        )
    return pd.DataFrame(rows)


def engineering_analytics_parity_verdict(table: "pd.DataFrame") -> str:
    if table.empty:
        return "MISMATCH"
    if "lane_error" in table.columns and table["lane_error"].notna().any():
        return "MISMATCH"
    verdicts = table.get("verdict")
    if verdicts is None or verdicts.empty:
        return "MISMATCH"
    return "MATCH" if (verdicts == "MATCH").all() else "MISMATCH"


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
    med_s = f"{float(med):.2f} °C mixing residual (median)" if pd_notna(med) else "mixing residual not computed (no damper feedback)"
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
