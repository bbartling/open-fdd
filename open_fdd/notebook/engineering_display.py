"""Reader-facing SQL and pandas blocks for engineering notebooks (no expanded pack SQL)."""
from __future__ import annotations

import ast
import importlib
import inspect
import re
from functools import lru_cache

from open_fdd.notebook import _data
from open_fdd.notebook.layout import wrap_python, wrap_sql
from open_fdd.notebook.engineering_sql import (
    authored_analytics_sql,
    authored_fault_sql,
    fold_unoccupied,
    reader_economizer_metrics_sql,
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
READER_MAX_WIDTH = 240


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
    """The part of the shipped rule file that decides the fault, with the default settings written in."""
    from open_fdd.notebook.engineering_sql import assert_reader_sql_no_fillers

    for with_step_before in (True, False):
        shown = authored_fault_sql(_data.authored_rule_sql(rule_id), rule_id, with_step_before=with_step_before)
        shown = fold_unoccupied(_fill_fault_placeholders(rule_id, _expand_includes(shown, rule_id), poll_seconds))
        if max(map(len, shown.splitlines())) <= READER_MAX_WIDTH:
            break                          # a step that lists a limit per sensor is named, not printed
    out = sanitize_shown_source(wrap_sql(shown))
    if len(out.splitlines()) > READER_MAX_LINES:
        raise ValueError(f"{rule_id} reader SQL has {len(out.splitlines())} lines (at most {READER_MAX_LINES})")
    assert_reader_sql_no_fillers(out, rule_id)
    return out


def _analytics_defaults() -> dict[str, str]:
    from open_fdd.analytics import box_plot, sql_zone_band, zone_band
    from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
    from open_fdd.analytics.si_thresholds import ECON_DIAG_DT_MIN_C
    from open_fdd.analytics.sql_bas_web import BAS_WEB_BAND_C
    from open_fdd.analytics.sql_mech_cooling import MECH_OAT_BIN_EDGES_C

    edges = MECH_OAT_BIN_EDGES_C
    return {
        "lo": f"{zone_band.DEFAULT_LO_C:.4g}", "hi": f"{zone_band.DEFAULT_HI_C:.4g}", "min_valid": "1", "threshold": "3.0", "window": "7",
        "max_gap_ms": str(int(ELAPSED_MAX_GAP_SECONDS * 1000)), "dt_min": f"{ECON_DIAG_DT_MIN_C:.4g}", "band": f"{BAS_WEB_BAND_C:.4g}",
        "per_series": str(box_plot.OUTLIERS_PER_SERIES), "total": str(box_plot.OUTLIERS_PER_CALL), "min_zones": str(sql_zone_band.ZONE_BAND_MIN_ZONES),
        "limit": "2000", "site_id": "'local'", "flag_filter": "", "window_filter": "",
        "bin_cases": f"WHEN oat < {edges[0]:.3g} THEN 0 /* one line per bin edge */ ELSE {len(edges)}",
    }


def reader_analytics_sql(name: str) -> str:
    """The shipped query without its shared steps, with the default settings written in and named."""
    from open_fdd.notebook.engineering_sql import assert_reader_sql_no_fillers

    if name == "economizer_metrics":
        out = reader_economizer_metrics_sql()
    else:
        values = _analytics_defaults()

        def fill(m: re.Match) -> str:
            value = values[m.group(1)]
            return value if not value or "/*" in value or value.startswith("'") else f"{value} /* {m.group(1)} */"

        out = re.sub(r"\{([a-z_]+)\}", fill, authored_analytics_sql(_data.analytics_sql(name), name))
    out = sanitize_shown_source(wrap_sql(out))
    if len(out.splitlines()) > READER_MAX_LINES:
        raise ValueError(f"{name} reader analytics SQL has {len(out.splitlines())} lines (at most {READER_MAX_LINES})")
    assert_reader_sql_no_fillers(out, name)
    return out


def engines_markdown(kind: str, computation_id: str) -> str:
    """Which engines run this SQL. DataFusion takes the same query; a few constructs are respelled for it."""
    from open_fdd.notebook.source_blocks import datafusion_changed_lines

    n = datafusion_changed_lines(kind, computation_id)
    same = "runs the same text" if not n else (
        f"runs the same query with {n} line{'s' if n > 1 else ''} respelled automatically, "
        "none of them in the fault test" if kind == "rule" else f"runs the same query with {n} line{'s' if n > 1 else ''} respelled automatically")
    return f"One SQL file for every engine: DuckDB, PostgreSQL and TimescaleDB run it as it is, and DataFusion {same}."


def _resolve_twin(name: str):
    from open_fdd.notebook.analytics import TWINS

    mod_name, qual = TWINS[name].split(":")
    fn_name = qual.rsplit(".", 1)[-1]
    return getattr(importlib.import_module(mod_name), fn_name)


@lru_cache(maxsize=128)
def reader_fault_pandas(rule_id: str) -> str:
    from open_fdd.notebook.engineering_pandas import fault_reader_pandas

    return wrap_python(fault_reader_pandas(rule_id))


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

    return wrap_python(analytics_reader_pandas(name))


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


PARITY_ROWS_SHOWN = 20


def show_analytics_parity(res) -> None:
    """Compare every row on the three engines, print the count, and show the first rows. A mismatch raises."""
    from open_fdd.notebook import datafusion as dfmod
    from open_fdd.notebook import style as st_

    if not dfmod.available():
        raise RuntimeError("DataFusion required for three-way notebook parity")
    table = engineering_analytics_parity_table(res)
    verdict = engineering_analytics_parity_verdict(table)
    print("Three-way parity:", verdict)
    shown = table.head(PARITY_ROWS_SHOWN)
    if len(table) > len(shown):
        print(f"{len(table):,} values compared, the first {len(shown)} are listed")
    st_.ipython_display().display(st_.base_style(shown).map(st_.verdict_css, subset=["verdict"]))
    if verdict != "MATCH":
        raise AssertionError(f"{res.name}: the three engines differ")


_CATALOG_LINK = "[Notebook catalog](../../README.md)"


def fault_reading_markdown(rule_id: str) -> str:
    """How to read the result, and one setting of this rule to try."""
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS
    from open_fdd.notebook.render import parameters, tunable

    if rule_id in METRIC_RULE_IDS:
        read = "This rule reports a number, not a fault time. The table lists it for each engine."
    else:
        read = "The table lists the fault time of each piece of equipment on each engine, and the difference, which should be 0."
    text = f"**How to read this.** {read} The data is synthetic, with faults planted in it, so the hours say nothing about a real building."
    # the sensor sweeps take a limit per sensor, not one setting
    settings = [p for p in parameters(rule_id).values() if p.get("effect_in_sql", True) and p["kind"] != "boolean"] if tunable(rule_id) else []
    pick = min(settings, key=lambda p: p["key"] == "confirm_min", default=None)     # the fault limit first, the delay last
    if pick:
        value = round(pick["default"] + pick["step"], 3)
        value = value if value <= pick["max"] else round(pick["default"] - pick["step"], 3)
        text += (f"\n\n**Try it.** Change one limit and run the comparison again: "
                 f"`nb.rule(\"{rule_id}\", tuning={{\"{pick['key']}\": {value:g}}}).compare(data).table()`")
    return f"{text}\n\n{_CATALOG_LINK} · [Rule docs](https://bbartling.github.io/open-fdd/rules/)"


def analytics_definition_markdown(name: str) -> str:
    from open_fdd import notebook as nb
    from open_fdd.parity import analytics_leg as leg

    keys = " and ".join(f"`{k}`" for k in leg.CASES[name].key)
    return f"{nb.analytics(name).description}. The result has one row for each {keys}. All values are SI."


def analytics_reading_markdown(name: str) -> str:
    from open_fdd.parity import analytics_leg as leg

    rel, absol = leg.CASES[name].tol
    how = " or ".join([f"{absol:g} absolute"] * bool(absol) + [f"{rel:g} relative"] * bool(rel))
    near = f"to within {how}" if how else "exactly"
    return (f"**How to read this.** Each row is one value from the three engines, and they must agree {near}. "
            f"The data is synthetic, so the numbers say nothing about a real building."
            f"\n\n{_CATALOG_LINK} · [Analytics SQL cookbook](https://bbartling.github.io/open-fdd/rules/sql-cookbook.html)")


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
