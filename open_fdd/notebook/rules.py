"""One fault rule for a notebook: its text, SQL and pandas code, and the comparison of both on a dataset."""
from __future__ import annotations

import importlib
import inspect
from functools import lru_cache

import pandas as pd

from open_fdd.notebook import _data, figures, style as st_
from open_fdd.notebook.data import Data, current
from open_fdd.notebook.render import TEXTBOOK_ALGORITHM_AUTHORED_RULES, algorithm_sql, parameters, render_sql
from open_fdd.notebook.style import fmt_delta, fmt_duration
from open_fdd.notebook.text import Math, math_for, title as rule_title

#: rules whose cookbook ``compute`` is a placeholder: the runner calls this function instead
PANDAS_OVERRIDE = {"ECON-3": ("open_fdd.rules.economizer_weather", "econ3_compute")}
VERDICTS = ["MATCH", "KNOWN DIFFERENCE", "MISMATCH", "SQL ONLY", "NO FAULT"]


class Source(str):
    """Source text that a notebook shows highlighted (``text/markdown``) and ``print`` shows as plain text."""

    lang = ""

    def __new__(cls, text: str, lang: str = ""):
        obj = super().__new__(cls, text)
        obj.lang = lang
        return obj

    def _repr_mimebundle_(self, include=None, exclude=None):
        return {"text/markdown": f"```{self.lang}\n{str(self).rstrip()}\n```", "text/plain": str(self)}


def _badge(v: str) -> str:
    bg, fg = st_.VERDICT_COLOURS.get(v, ("#e5e7eb", "#374151"))
    return f'<span style="background:{bg};color:{fg};font-weight:600;padding:2px 9px;border-radius:10px;font-size:12px">{v}</span>'


def _dur(h) -> str:
    return "n/a" if h is None else fmt_duration(h)


def _delta(p, q) -> str:
    return "n/a" if p is None or q is None else fmt_delta(p - q)


def _fmt_metric_field(key: str, val) -> str:
    if val is None:
        return "n/a"
    if key == "comfort_pct":
        return f"{float(val):.1f}"
    if key.endswith("_temp"):
        return f"{float(val):.2f}"
    if "hours" in key or key == "fault_hours":
        return fmt_duration(float(val))
    return str(val)


def _metric_tolerance_label(key: str) -> str:
    from open_fdd.notebook.metric_twins import METRIC_ABS_TOL, METRIC_FIELD_UNITS, METRIC_FP_TOL

    fp = METRIC_FP_TOL.get(key)
    if fp is not None:
        rel, abs_tol = fp
        if key.endswith("_temp"):
            return f"max({abs_tol:g} °C, {rel:g}·max(|a|,|b|))"
        return f"max({abs_tol:g}, {rel:g}·max(|a|,|b|))"
    tol = METRIC_ABS_TOL.get(key)
    if tol is None:
        return ""
    unit = METRIC_FIELD_UNITS.get(key, "")
    if key == "comfort_pct":
        return f"±{tol} pp"
    if key.endswith("_temp"):
        return f"±{tol} °C"
    if "hours" in key or key == "fault_hours":
        return f"±{tol} h"
    return f"±{tol}"


def _metric_field_delta(key: str, a, b) -> str:
    from open_fdd.notebook.metric_twins import METRIC_ABS_TOL

    if a is None and b is None:
        return "—"
    if a is None or b is None:
        return "missing"
    d = float(a) - float(b)
    if key == "comfort_pct":
        sign = "+" if d >= 0 else "−"
        body = f"{sign}{abs(d):.2f} pp"
    elif key.endswith("_temp"):
        sign = "+" if d >= 0 else "−"
        body = f"{sign}{abs(d):.2f} °C"
    elif "hours" in key or key == "fault_hours":
        return fmt_delta(d)
    else:
        sign = "+" if d >= 0 else "−"
        body = f"{sign}{abs(d):.4g}"
    from open_fdd.notebook.metric_twins import METRIC_FP_TOL, _finite_float, metric_fp_close

    fp = METRIC_FP_TOL.get(key)
    if fp is not None:
        fa, fb = _finite_float(a), _finite_float(b)
        if fa is not None and fb is not None and metric_fp_close(fa, fb, rel=fp[0], abs_tol=fp[1]):
            return f"{body} (within tol)"
    tol = METRIC_ABS_TOL.get(key)
    if tol is not None and abs(d) <= tol:
        return f"{body} (within tol)"
    return body


class Rule:
    """A rule of the SQL pack: ``.math``, ``.sql``, ``.pandas`` / ``.pandas_source`` and ``.compare(data)``.

    ``tuning``: tuner overrides by catalog key in SI (for example ``{"confirm_min": 20}``); the SQL is rendered with them and the pandas
    twin runs with them. The defaults and ranges are in ``.parameters``.
    """

    def __init__(self, rule_id: str, tuning: dict | None = None):
        if rule_id not in _data.pack()["rules"]:
            raise KeyError(f"{rule_id!r} is not a rule of the SQL pack; see open_fdd.notebook.rule_ids()")
        self.id = rule_id
        self.tuning = dict(tuning) if tuning else None
        self.catalog = _data.catalog()[rule_id]
        if self.tuning:
            render_sql(rule_id, self.tuning)   # fail now on an unknown key or an out-of-range value

    def __repr__(self) -> str:
        return f"Rule({self.id!r}{', tuning=' + repr(self.tuning) if self.tuning else ''}): {self.title}"

    # ---------------------------------------------------------------- text
    @property
    def title(self) -> str:
        return rule_title(self.id)

    @property
    def why(self) -> str:
        """What the rule means, in plain English."""
        return self.math.why

    @property
    def math(self) -> Math:
        """The fault condition as an equation with its symbols (SI units and defaults), confirmation and gating."""
        return math_for(self.id)

    @property
    def equipment_kinds(self) -> list[str]:
        return list(self.catalog.get("equipment_kinds") or [])

    @property
    def required_roles(self) -> list[str]:
        return list(self.catalog.get("required_roles", []))

    @property
    def optional_roles(self) -> list[str]:
        return [r for r in self.catalog.get("optional_roles", []) if r not in self.required_roles]

    @property
    def parameters(self) -> dict:
        """The tuning parameters (key -> label, default, min, max, unit) from the tuning catalog."""
        return parameters(self.id)

    # ---------------------------------------------------------------- code
    @property
    def algorithm_sql(self) -> Source:
        """Authored fault logic for readers: fragments inlined, defaults as named literals."""
        return Source(algorithm_sql(self.id, self.tuning), "sql")

    @property
    def sql(self) -> Source:
        """Expanded SQL the engines execute (parity ``compare()`` uses this; notebooks show ``algorithm_sql``)."""
        return Source(render_sql(self.id, self.tuning), "sql")

    @property
    def timeline_sql(self) -> Source | None:
        """The SQL of the 0/1 fault lane (the same rule per sample), or None."""
        text = render_sql(self.id, self.tuning, "timeline_sql")
        return Source(text, "sql") if text else None

    @property
    def pandas(self):
        """The pandas twin (a function ``compute(df, ...)``), or None for a rule that is SQL only."""
        from open_fdd.parity.pandas_ref import PANDAS_ID
        from open_fdd.rules import RULES_BY_ID

        rule = RULES_BY_ID.get(PANDAS_ID.get(self.id, self.id))
        if rule is None:
            return None
        if rule.id in PANDAS_OVERRIDE:
            mod, name = PANDAS_OVERRIDE[rule.id]
            return getattr(importlib.import_module(mod), name)
        return rule.compute

    @property
    def pandas_name(self) -> str | None:
        fn = self.pandas
        return None if fn is None else f"{fn.__module__}.{fn.__name__}"

    @property
    def pandas_source(self) -> Source | None:
        """The source of the pandas twin, or None."""
        fn = self.pandas
        if fn is None:
            return None
        return Source(inspect.getsource(fn), "python")

    @property
    def inline_pandas_source(self) -> Source | None:
        """Notebook display: real helpers inlined via ``pandas_notebook_block`` (textbook pilots)."""
        from open_fdd.notebook import source_blocks as sb

        if self.id in TEXTBOOK_ALGORITHM_AUTHORED_RULES:
            block, _ = sb.pandas_notebook_block(self.id)
            if block:
                return Source(block, "python")
        return self.pandas_source

    def side_by_side(self) -> None:
        """SQL algorithm view and the pandas twin in a two-column layout (IPython / Jupyter)."""
        from importlib.metadata import PackageNotFoundError, version

        ipd = st_.ipython_display()
        HTML, display = ipd.HTML, ipd.display

        try:
            pkg = version("open-fdd")
        except PackageNotFoundError:
            pkg = "editable"
        sql = str(self.algorithm_sql).rstrip()
        py = str(self.inline_pandas_source).rstrip() if self.inline_pandas_source else None
        esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;")
        py_block = (
            f'<pre style="margin:0;font-size:11px;white-space:pre-wrap">{esc(py)}</pre>'
            if py
            else "<p><em>SQL only — no pandas twin.</em></p>"
        )
        params_block = ""
        if self.id in TEXTBOOK_ALGORITHM_AUTHORED_RULES:
            rows = []
            for key, meta in self.parameters.items():
                rows.append(
                    f"<tr><td>{esc(key)}</td><td>{esc(str(meta.get('default')))}</td>"
                    f"<td>{esc(meta.get('unit', ''))}</td></tr>"
                )
            if rows:
                params_block = (
                    '<p style="grid-column:1/-1;margin:8px 0 4px;font-size:11px">'
                    "<b>Parameters</b> (defaults; resolved SQL is in the appendix)</p>"
                    '<table style="grid-column:1/-1;font-size:11px;border-collapse:collapse">'
                    "<tr><th>key</th><th>default</th><th>unit</th></tr>"
                    + "".join(rows)
                    + "</table>"
                )
        html = (
            '<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start">'
            f'<p style="grid-column:1/-1;margin:0 0 4px;font-size:11px;color:#555">'
            f"open-fdd {pkg} · SQL algorithm view · pandas twin</p>"
            f'{params_block}'
            f'<div><p><b>SQL</b> (authored template)</p><pre style="margin:0;font-size:11px;white-space:pre-wrap">{esc(sql)}</pre></div>'
            f"<div><p><b>pandas</b></p>{py_block}</div></div>"
        )
        display(HTML(html))

    # ---------------------------------------------------------------- compare
    def compare(self, data=None, tuning: dict | None = None) -> "Result":
        """Run DuckDB SQL, DataFusion (when installed), and the pandas twin on ``data`` and compare fault hours."""
        data = current(data)
        tuning = tuning if tuning is not None else self.tuning
        return Result(self, data, data.evaluate(self.id, tuning), dict(tuning) if tuning else None)


class Result:
    """The comparison of a rule's SQL and pandas results: ``.verdict``, fault hours per side, ``.plot()``. Shows itself as a table."""

    def __init__(self, rule: Rule, data: Data, ev, tuning):
        self.rule = rule
        self.rule_id = rule.id
        self.data = data
        self.ev = ev
        self.tuning = tuning

    def __repr__(self) -> str:
        p, q = self.totals[0], self.totals[1]
        return f"Result({self.rule_id}: {self.verdict}, pandas {_dur(p)}, SQL {_dur(q)})"

    @property
    def status(self) -> str:
        """MATCH, KNOWN DIFFERENCE, MISMATCH, or why there is no comparison."""
        return self.ev.status

    @property
    def hours(self) -> dict:
        """``{equipment: (pandas, DuckDB SQL, DataFusion | None)}`` fault hours per equipment."""
        return {e: tuple(v) for e, v in self.ev.hours.items()}

    @property
    def totals(self) -> tuple:
        """(pandas, DuckDB SQL, DataFusion) summed over equipment; DataFusion is None when not installed."""
        from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY, METRIC_RULE_IDS

        if self.rule_id in METRIC_RULE_IDS and self.ev.metric_detail:
            pk = METRIC_PRIMARY_KEY[self.rule_id]

            def agg(xs):
                if not xs:
                    return None
                if pk in ("avg_zone_temp", "comfort_pct"):
                    return sum(xs) / len(xs)
                return sum(xs)
            out = []
            for i, leg in enumerate(("pandas", "sql", "datafusion")):
                if leg == "datafusion" and not self.datafusion_installed:
                    out.append(None)
                    continue
                xs = [
                    f[leg]
                    for fields in self.ev.metric_detail.values()
                    for f in fields
                    if f["key"] == pk and f.get(leg) is not None
                ]
                xs = [float(x) for x in xs]
                out.append(agg(xs))
            return tuple(out)
        out = []
        for i in (0, 1, 2):
            vals = [v[i] for v in self.ev.hours.values() if len(v) > i and v[i] is not None]
            out.append(sum(vals) if vals else None)
        return tuple(out)

    @property
    def pandas_hours(self):
        return self.totals[0]

    @property
    def sql_hours(self):
        return self.totals[1]

    @property
    def datafusion_hours(self):
        return self.totals[2]

    @property
    def datafusion_installed(self) -> bool:
        return self.ev.datafusion_match is not None

    @property
    def verdict(self) -> str:
        """MATCH, KNOWN DIFFERENCE, MISMATCH, SQL ONLY (no pandas twin), NO FAULT (agree, nothing fired), or the raw status."""
        from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

        s = self.status
        if s == "NO PANDAS TWIN":
            return "SQL ONLY"
        if s == "MATCH":
            if self.rule_id in METRIC_RULE_IDS:
                if self.datafusion_installed and self.ev.datafusion_match is not True:
                    return "MISMATCH"
                return "MATCH"
            p, q = self.totals[0], self.totals[1]
            base = "NO FAULT" if not (p or 0) and not (q or 0) else "MATCH"
            if self.datafusion_installed and self.ev.datafusion_match is not True:
                return "MISMATCH"
            return base
        return s

    @property
    def ok(self) -> bool:
        """True when pandas, DuckDB SQL, and DataFusion all agree (fault hours or metric outputs)."""
        if self.verdict not in ("MATCH", "NO FAULT"):
            return False
        if self.datafusion_installed and self.ev.datafusion_match is not True:
            return False
        return True

    @property
    def known_difference(self) -> str | None:
        """The listed reason when the verdict is KNOWN DIFFERENCE."""
        return self.data.policy.known.get(self.rule_id) if self.status == "KNOWN DIFFERENCE" else None

    def metric_table(self) -> pd.DataFrame:
        """Compared metric fields per equipment (metric / utility rules only)."""
        from open_fdd.notebook.metric_twins import METRIC_FIELD_UNITS

        rows: list[dict] = []
        detail = self.ev.metric_detail or {}
        for eid in sorted(detail):
            for f in detail[eid]:
                key, unit = f["key"], f.get("unit") or METRIC_FIELD_UNITS.get(f["key"], "")
                p, q, d = f.get("pandas"), f.get("sql"), f.get("datafusion")
                tol = _metric_tolerance_label(key)
                row = {
                    "Equipment": eid,
                    "Field": key,
                    "Unit": unit,
                    "Tolerance": tol or "—",
                    "pandas": _fmt_metric_field(key, p),
                    "SQL (DuckDB)": _fmt_metric_field(key, q),
                    "Δ pandas − SQL": _metric_field_delta(key, p, q),
                }
                if self.datafusion_installed:
                    row["DataFusion"] = _fmt_metric_field(key, d)
                    row["Δ SQL − DataFusion"] = _metric_field_delta(key, q, d)
                rows.append(row)
        cols = ["Equipment", "Field", "Unit", "Tolerance", "pandas", "SQL (DuckDB)", "Δ pandas − SQL"]
        if self.datafusion_installed:
            cols += ["DataFusion", "Δ SQL − DataFusion"]
        return pd.DataFrame(rows, columns=cols)

    def table(self) -> pd.DataFrame:
        """Fault time per equipment: pandas, DuckDB SQL, optional DataFusion."""
        from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

        if self.rule_id in METRIC_RULE_IDS and self.ev.metric_detail:
            return self.metric_table()
        rows = []
        for e, vals in self.hours.items():
            p = vals[0] if len(vals) > 0 else None
            q = vals[1] if len(vals) > 1 else None
            d = vals[2] if len(vals) > 2 else None
            row = {"Equipment": e, "pandas": _dur(p), "SQL (DuckDB)": _dur(q), "Δ pandas − SQL": _delta(p, q)}
            if self.datafusion_installed:
                row["DataFusion"] = _dur(d)
                row["Δ SQL − DataFusion"] = _delta(q, d)
            rows.append(row)
        cols = ["Equipment", "pandas", "SQL (DuckDB)", "Δ pandas − SQL"]
        if self.datafusion_installed:
            cols += ["DataFusion", "Δ SQL − DataFusion"]
        return pd.DataFrame(rows, columns=cols)

    def _repr_html_(self) -> str:
        from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY, METRIC_FIELD_UNITS, METRIC_RULE_IDS

        v = self.verdict
        if self.rule_id in METRIC_RULE_IDS and self.ev.metric_detail:
            pk = METRIC_PRIMARY_KEY[self.rule_id]
            unit = METRIC_FIELD_UNITS.get(pk, "")
            p, q, d = self.totals[0], self.totals[1], self.totals[2] if len(self.totals) > 2 else None
            detail = self.ev.metric_detail
            n_eq = len(detail)
            n_rep = sum(
                1
                for fields in detail.values()
                for f in fields
                if f["key"] == pk and f.get("sql") is not None
            )
            if pk in ("avg_zone_temp", "comfort_pct"):
                scope = f"mean of {n_rep}/{n_eq} reporting ({unit})"
            else:
                scope = f"total over {n_rep}/{n_eq} equipment ({unit})"
            tol = _metric_tolerance_label(pk)
            head = (
                f"{_badge(v)} &nbsp;metric <code>{pk}</code>, {scope}: "
                f"pandas <b>{_fmt_metric_field(pk, p)}</b> · SQL <b>{_fmt_metric_field(pk, q)}</b> · "
                f"Δ {_metric_field_delta(pk, p, q)}"
                + (f" · tol {tol}" if tol else "")
            )
            if self.datafusion_installed:
                head += f" · DataFusion <b>{_fmt_metric_field(pk, d)}</b> · Δ {_metric_field_delta(pk, q, d)}"
            out = [head]
            if not self.ev.metric_detail:
                return f"<b>{self.rule_id}</b> {_badge(v)} No equipment was assessed on this dataset."
        elif not self.ev.hours:
            return f"<b>{self.rule_id}</b> {_badge(v)} No equipment was assessed on this dataset."
        else:
            p, q, d = self.totals[0], self.totals[1], self.totals[2] if len(self.totals) > 2 else None
            out = [f"{_badge(v)} &nbsp;fault time, all equipment: pandas <b>{_dur(p)}</b> · SQL <b>{_dur(q)}</b> · Δ {_delta(p, q)}"]
        if self.rule_id not in METRIC_RULE_IDS and self.datafusion_installed:
            out[0] += f" · DataFusion <b>{_dur(d)}</b> · Δ SQL−DF {_delta(q, d)}"
        if self.ev.datafusion_error and self.status not in ("SQL ERROR", "PANDAS ERROR"):
            out.append(f"<div style='color:#b45309;font-size:12px'><b>DataFusion:</b> {self.ev.datafusion_error}</div>")
        if self.known_difference:
            out.append("<div style='border-left:3px solid #e0a100;background:#fff8e1;padding:4px 10px;font-size:12px'>"
                       f"<b>Known difference.</b> {self.known_difference}</div>")
        if self.status == "MISMATCH":
            out.append("<b style='color:#b91c1c'>UNEXPECTED MISMATCH: not on the known-difference list.</b>")
        if self.status in ("SQL ERROR", "PANDAS ERROR"):
            out.append(f"<b style='color:#b91c1c'>{self.status}:</b> {self.ev.error}")
        out.append(st_.base_style(self.table()).to_html())
        return "".join(out)

    def plot(self, equip: str | None = None) -> None:
        """Signals of the rule and the pandas and SQL fault lanes (0/1, bottom) for the equipment with most fault time (or ``equip``)."""
        if not self.ev.hours:
            print("No equipment was assessed on this dataset.")
            return
        if self.verdict == "NO FAULT":
            print("No fault hours on this dataset (both sides agree); parity lanes are still drawn.")
        hrs = self.ev.hours
        equip = equip or max(hrs, key=lambda e: ((hrs[e][1] or 0.0), (hrs[e][0] or 0.0), (hrs[e][2] or 0.0) if len(hrs[e]) > 2 else 0.0))
        print(f"Plotted: {equip}" + (", the equipment with most fault time" if len(hrs) > 1 else ""))
        with st_.matplotlib().rc_context(st_.STYLE):
            figures.draw(self, equip)


def rule(rule_id: str, tuning: dict | None = None) -> Rule:
    """The rule ``rule_id`` of the shipped catalog (``tuning``: SI overrides by catalog key)."""
    return Rule(rule_id, tuning)


def rule_ids() -> list[str]:
    """Every rule of the SQL pack."""
    return _data.rule_ids()


def scoreboard_frame(ids=None, data=None) -> pd.DataFrame:
    """One row per rule: description, equipment, fault time of both sides, the difference and the verdict."""
    data = current(data)
    ids = list(ids) if ids else rule_ids()
    data.prefetch(ids)
    rows = []
    from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY, METRIC_RULE_IDS

    for rid in ids:
        res = rule(rid).compare(data)
        p, q, d = res.totals[0], res.totals[1], res.totals[2] if len(res.totals) > 2 else None
        cat = _data.catalog().get(rid, {})
        if rid in METRIC_RULE_IDS:
            pk = METRIC_PRIMARY_KEY[rid]
            fmt = lambda v: _fmt_metric_field(pk, v)
            delta = lambda a, b: _metric_field_delta(pk, a, b)
        else:
            fmt, delta = _dur, _delta
        row = {"Rule": rid, "What it detects": cat.get("description") or "", "Equipment": ", ".join(cat.get("equipment_kinds") or []) or "any",
               "pandas": fmt(p), "SQL": fmt(q), "Δ pandas − SQL": delta(p, q), "Verdict": res.verdict}
        if res.datafusion_installed:
            row["DataFusion"] = fmt(d)
            row["Δ SQL − DF"] = delta(q, d)
        rows.append(row)
    return pd.DataFrame(rows)


@lru_cache(maxsize=1)
def _coverage_manifest() -> dict:
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    return json.loads((root / "tests/parity/coverage.json").read_text(encoding="utf-8"))["rules"]


def sql_only_rule_ids() -> frozenset[str]:
    """Rules with no pandas oracle (metrics/utilities); SQL and DataFusion still run in the notebook."""
    rules = _coverage_manifest()
    return frozenset(rid for rid, row in rules.items() if not row.get("pandas"))


def pandas_twin_rule_ids() -> frozenset[str]:
    rules = _coverage_manifest()
    return frozenset(rid for rid, row in rules.items() if row.get("pandas"))


def three_engine_parity_coverage(data=None) -> dict:
    """Strict three-engine parity for all 92 rules (fault hours or metric outputs on inject)."""
    from open_fdd.notebook import datafusion as df

    data = current(data)
    todo = rule_ids()
    data.prefetch(todo)
    ok = mismatch = sql_err = pan_err = 0
    for rid in todo:
        res = rule(rid).compare(data)
        if res.status in ("SQL ERROR", "PANDAS ERROR"):
            sql_err += int(res.status == "SQL ERROR")
            pan_err += int(res.status == "PANDAS ERROR")
            continue
        if res.ok:
            ok += 1
        else:
            mismatch += 1
    return {
        "installed": df.available(),
        "rules": len(todo),
        "ok": ok,
        "mismatch": mismatch,
        "sql_errors": sql_err,
        "pandas_errors": pan_err,
    }


def datafusion_coverage(data=None) -> dict:
    """DataFusion rule leg vs DuckDB on this dataset (requires ``open-fdd[datafusion]``).

    ``executed`` counts rules that planned without error; ``errors`` counts planning or runtime failures.
    ``match_sql`` counts executed rules whose fault hours agree with DuckDB.
    """
    from open_fdd.notebook import datafusion as df

    data = current(data)
    ids = rule_ids()
    data.prefetch(ids)
    if not df.available():
        return {"installed": False, "rules": len(ids), "attempted": 0, "executed": 0, "match_sql": 0, "errors": 0}
    executed = match = errors = 0
    for rid in ids:
        ev = data.evaluate(rid)
        if ev.datafusion_error:
            errors += 1
            continue
        if ev.df_rows is not None:
            executed += 1
            if ev.datafusion_match:
                match += 1
    return {
        "installed": True,
        "rules": len(ids),
        "attempted": len(ids),
        "executed": executed,
        "match_sql": match,
        "errors": errors,
    }


def scoreboard(ids=None, data=None) -> None:
    """Verdict counts and the styled table of the given rules (default: every rule), all run on ``data``."""
    display = st_.ipython_display().display

    df = scoreboard_frame(ids, data)
    counts = df["Verdict"].value_counts()
    print("   ".join(f"{k}: {v}" for k, v in counts.items()), f"   (total {len(df)} rules)")
    display(st_.base_style(df).map(st_.verdict_css, subset=["Verdict"]))
