#!/usr/bin/env python3
"""Build the parity notebooks (pandas vs SQL, with plots): one per fault-rule family plus one for the analytics queries.

    python scripts/gen_parity_notebooks.py                       # build + execute everything into build/notebooks (git-ignored)
    python scripts/gen_parity_notebooks.py --only vav            # one family notebook (see FAMILIES), or `analytics`, or `all`
    python scripts/gen_parity_notebooks.py --no-execute          # cells only, no outputs
    python scripts/gen_parity_notebooks.py --out /tmp/nb --jobs 3

The cells are generated from the code on this checkout, so the rule SQL and the pandas source shown in each section are
the code that runs. The text of each rule (description, equation, symbols) is in ``examples/notebooks/rule_math*.py``; the
defaults and units in the symbol lists are read from ``sql/fdd/tuning_catalog.json``. Every rule of the SQL pack must be in
exactly one family (see ``family_of``): a new rule stops the generator until it is mapped and described. With ``--only all``
(the default) an index ``README.md`` is written next to the notebooks. Needs the ``oracle`` and ``test`` extras (pandas,
duckdb), matplotlib, nbformat, nbconvert and ipykernel. The notebooks are published by ``.github/workflows/parity-notebooks.yml``
to the ``notebooks`` branch.
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import inspect
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NB_SRC = ROOT / "examples" / "notebooks"
sys.path.insert(0, str(NB_SRC))

import nbformat  # noqa: E402
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook  # noqa: E402

SEED, EQUIPS, DAYS = 0, 2, 7
PUBLISHED = "https://github.com/bbartling/open-fdd/blob/notebooks/"
VERDICTS = ["MATCH", "KNOWN DIFFERENCE", "MISMATCH", "SQL ONLY", "NO FAULT"]

# ----------------------------------------------------------------------------------------------------------------------
# families: rule id -> notebook. EXACT wins over PREFIX; a rule that matches neither stops the generator.
# ----------------------------------------------------------------------------------------------------------------------
FAMILIES = {   # slug: (title, one-line description for the index)
    "sensor-validation": ("Sensor validation", "Range, flatline, spike, rate, stale data, copied and clipped signals, mixing envelope, missing zone sensor."),
    "ahu-air-side": ("AHU air side", "ASHRAE Guideline 36 fault conditions FC1 to FC15, supply air, duct static, coils, valves, filters and reset advisories."),
    "ahu-economizer": ("AHU economizer and outdoor air", "Economizer, outdoor-air fraction, damper leakage and mechanical cooling in cool weather."),
    "vav": ("VAV terminal units", "Zone comfort, night setback, reheat, damper, airflow and parent-AHU checks of VAV boxes."),
    "fcu": ("Fan coil units", "Coil delivery, passing valves, damper feedback, CO2 ventilation, deadband and mode cycling of fan coils."),
    "central-plant": ("Central plant", "Chilled water, condenser water and cooling tower, hot water and trim-and-respond advisories, heat pump."),
    "operation": ("Schedules, cycling and hunting", "Unoccupied and always-on runtime, short cycling, control-output hunting."),
    "weather-utility-metrics": ("Weather, utility and summary metrics", "Outdoor temperature checks, BAS vs utility energy, and the zone and fan summary metrics."),
}
EXACT = {
    "FCU-SENSOR-NULL": "sensor-validation",
    "CMD-1": "ahu-air-side", "COIL-PERF": "ahu-air-side", "FILTER-LOAD": "ahu-air-side", "VLV-1": "ahu-air-side", "RESET-1": "ahu-air-side", "TRIM-1": "ahu-air-side",
    "OA-1": "ahu-economizer", "DMP-1": "ahu-economizer", "MECH-OAT-1": "ahu-economizer",
    "TRIM-3": "central-plant", "TRIM-4": "central-plant", "HP-1": "central-plant",
    "SHORT-CYCLE": "operation", "PID-HUNT-1": "operation",
    "WX-1": "weather-utility-metrics", "OAT-METEO": "weather-utility-metrics",
    "AVG-ZONE-TEMP": "weather-utility-metrics", "FAN-RUNTIME-HOURS": "weather-utility-metrics", "FAULT-ELAPSED-HOURS": "weather-utility-metrics",
    "ZONE-COMFORT-PCT": "weather-utility-metrics",
}
PREFIX = [   # (regex on the rule id, family); the first match wins
    (r"SV-", "sensor-validation"), (r"XS-", "sensor-validation"),
    (r"FCU-", "fcu"), (r"FC\d", "ahu-air-side"), (r"AHU-", "ahu-air-side"),
    (r"ECON-", "ahu-economizer"), (r"VAV-", "vav"),
    (r"CHW-", "central-plant"), (r"CW-", "central-plant"), (r"HW-", "central-plant"),
    (r"SCHED-", "operation"), (r"UTIL-", "weather-utility-metrics"),
]


def family_of(rid: str) -> str:
    if rid in EXACT:
        return EXACT[rid]
    for pat, fam in PREFIX:
        if re.match(pat, rid):
            return fam
    raise SystemExit(f"rule {rid!r} is in no notebook family: add it to EXACT or PREFIX in scripts/gen_parity_notebooks.py "
                     "and describe it in examples/notebooks/rule_math_*.py")


def family_rules(pack_ids) -> dict[str, list[str]]:
    fam: dict[str, list[str]] = {slug: [] for slug in FAMILIES}
    for rid in sorted(pack_ids):
        fam[family_of(rid)].append(rid)
    assert sorted(r for v in fam.values() for r in v) == sorted(pack_ids), "every pack rule must be in exactly one family"
    empty = [s for s, v in fam.items() if not v]
    if empty:
        raise SystemExit(f"families with no rule: {empty}")
    return fam


def fname(slug: str) -> str:
    return f"faults_{slug.replace('-', '_')}.ipynb"


ANALYTICS_FILE = "analytics_sql_vs_pandas.ipynb"


# ----------------------------------------------------------------------------------------------------------------------
# markdown pieces
# ----------------------------------------------------------------------------------------------------------------------

def rel(path: str) -> str:
    return Path(path).resolve().relative_to(ROOT).as_posix()


def anchor(text: str) -> str:
    """GitHub heading slug: lowercase, punctuation other than hyphen and underscore dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")


def fence(lang: str, code: str) -> str:
    return f"```{lang}\n{code.rstrip()}\n```"


def details(summary: str, body: str) -> str:
    """A collapsed block. The blank lines after <summary> and before </details> are needed for GitHub to render the fence."""
    return f"<details>\n<summary>{summary}</summary>\n\n{body}\n\n</details>"


PANDAS_OVERRIDE = {   # rules whose cookbook ``compute`` is a placeholder: the runner calls this function instead
    "ECON-3": ("open_fdd.rules.economizer_weather", "econ3_compute"),
}


def pandas_source(rule_id: str):
    """(function name, path, line, source) of the pandas twin of an SQL rule id, or None."""
    from open_fdd.parity.pandas_ref import PANDAS_ID
    from open_fdd.rules import RULES_BY_ID

    rule = RULES_BY_ID.get(PANDAS_ID.get(rule_id, rule_id))
    if rule is None:
        return None
    fn = rule.compute
    if rule.id in PANDAS_OVERRIDE:
        mod, name = PANDAS_OVERRIDE[rule.id]
        fn = getattr(importlib.import_module(mod), name)
    lines, start = inspect.getsourcelines(fn)
    return fn.__name__, rel(inspect.getsourcefile(fn)), start, "".join(lines)


class Ctx:
    """Catalog, tuning and gate data shared by all rule sections."""

    def __init__(self):
        from open_fdd.parity.pandas_ref import PANDAS_ID
        from open_fdd.rules import RULES_BY_ID

        self.pack = json.loads((ROOT / "sql/fdd/generated/pack-postgres.json").read_text(encoding="utf-8"))
        self.catalog = {r["id"]: r for r in json.loads((ROOT / "sql/fdd/generated/fdd-catalog.json").read_text(encoding="utf-8"))["rules"]}
        self.tuning = {r["rule_id"]: r for r in json.loads((ROOT / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
        spec = importlib.util.spec_from_file_location("ofdd_docs_units", ROOT / "scripts" / "nf" / "docs_units.py")
        self.du = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.du)
        self.pandas_id, self.rules_by_id = PANDAS_ID, RULES_BY_ID
        import rule_math
        self.math, self.names, self.gate = rule_math.MATH, rule_math.NAMES, rule_math.GATE
        self.check_gates()

    def check_gates(self):
        """Every fault rule has SQL gating text, and a SQL startup holdoff or GL36 mode delay is never left out of it."""
        for rid, rule in self.pack["rules"].items():
            if self.math[rid]["kind"] == "metric":
                continue
            g = self.gate.get(rid)
            if g is None:
                raise SystemExit(f"rule_math_gate.py: no gating text for {rid}")
            sql = rule["sql"]
            if ("startup_ok" in sql) != ("Startup holdoff of" in g["gate"]) or ("mode_stable" in sql) != ("Guideline 36 mode delay" in g["gate"]):
                raise SystemExit(f"rule_math_gate.py: {rid} gating text does not match the SQL holdoff / mode delay")

    def title(self, rid: str) -> str:
        if rid in self.names:
            return self.names[rid]
        rule = self.rules_by_id.get(self.pandas_id.get(rid, rid))
        return rule.title if rule else self.catalog[rid]["description"]


def param_line(ctx: Ctx, rid: str, entry: tuple) -> str:
    sym, text = entry[0], entry[1]
    line = f"- ${sym}$: {text}"
    if len(entry) > 2:
        p = ctx.tuning[rid]["parameters"][entry[2]]
        unit = ctx.du.param_unit(p)[0]
        v = p["default"]
        shown = f"{v:.4g}" if isinstance(v, float) else str(v)
        line += f"; default **{shown} {unit}** (`{entry[2]}`)"
    return line


RUN_PROOF = ("Run proof (`require_run_proof`, default on): a sample counts only while the resolved run proof is on, and equipment with no "
             "run proof at all is skipped (not assessed), never reported healthy.")


def gating_text(ctx: Ctx, rid: str) -> str:
    """The SQL gating, from rule_math_gate.py, plus the run-proof sentence for gated rules and the pandas difference, if any."""
    g = ctx.gate[rid]
    parts = [g["gate"]]
    if ctx.catalog[rid].get("operating_status") == "gated":
        parts.append(RUN_PROOF)
    out = " ".join(parts)
    if g["pdiff"]:
        out += f"\n\n**pandas differs.** {g['pdiff']}"
    return out


def confirm_text(ctx: Ctx, rid: str) -> str:
    if ctx.gate.get(rid, {}).get("confirm"):
        return ctx.gate[rid]["confirm"]
    secs = ctx.catalog[rid].get("confirm_seconds") or 0
    if secs <= 0:
        return "No confirmation delay: a sample that meets the condition counts at once."
    import nbstyle
    t = nbstyle.fmt_duration(secs / 3600.0)
    tunable = "confirm_min" in ctx.tuning.get(rid, {}).get("parameters", {})
    src = "the default `confirm_min`" if tunable else "fixed, not a tuning parameter"
    return (f"A fault is reported only after $c(t)$ has held without interruption for **{t}** ({src}); "
            "a data gap longer than one hour restarts the count.")


def math_cell(ctx: Ctx, rid: str) -> str:
    m = ctx.math[rid]
    metric = m["kind"] == "metric"
    out = [f"**{'Definition' if metric else 'Fault condition, per sample'}**", f"$$\n{m['eq']}\n$$", "where", "\n".join(param_line(ctx, rid, w) for w in m["where"])]
    if not metric:
        out.append(f"**Confirmation.** {confirm_text(ctx, rid)}")
        out.append(f"**Gating (SQL).** {gating_text(ctx, rid)}")
    if m["note"]:
        out.append(f"**Note.** {m['note']}")
    return "\n\n".join(out)


def head_cell(ctx: Ctx, rid: str, heading: str = "###") -> str:
    cat = ctx.catalog[rid]
    kinds = ", ".join(cat.get("equipment_kinds") or []) or "any equipment"
    roles = ", ".join(f"`{r}`" for r in cat.get("required_roles", []))
    nopt = len(set(cat.get("optional_roles", [])) - set(cat.get("required_roles", [])))
    if roles:
        reads = f"Required roles: {roles}" + (f" (and {nopt} optional)" if nopt else "")
    else:
        reads = f"Optional roles only ({nopt})" if nopt else "No required roles"
    return f"{heading} {rid} · {ctx.title(rid)}\n\n{ctx.math[rid]['why']}\n\n<sub>Equipment: {kinds}. {reads}.</sub>"


def sql_cell(ctx: Ctx, rid: str) -> str:
    r = ctx.pack["rules"][rid]
    out = ["**SQL** · `pack-postgres.json`, runs unchanged on DuckDB and Timescale", fence("sql", r["sql"])]
    if r.get("timeline_sql"):
        out.append(details("SQL fault lane (<code>timeline_sql</code>, the 0/1 lane drawn below)", fence("sql", r["timeline_sql"])))
    return "\n\n".join(out)


def pandas_cell(rid: str) -> str:
    src = pandas_source(rid)
    if not src:
        return "**pandas** · none: this rule is SQL only (see `open_fdd.parity.pandas_ref.twin_rule_ids`)."
    name, path, line, code = src
    return f"**pandas** · twin `{name}`, `{path}:{line}`\n\n{fence('python', code)}"


def quiet_block(ctx: Ctx, rid: str) -> str:
    body = "\n\n".join([ctx.math[rid]["why"], math_cell(ctx, rid), sql_cell(ctx, rid), pandas_cell(rid)])
    return details(f"<b>{rid}</b> · {ctx.title(rid)}", body)


# ----------------------------------------------------------------------------------------------------------------------
# notebooks
# ----------------------------------------------------------------------------------------------------------------------

HOW_TO_READ = (
    "**Verdicts.** `MATCH`: fault hours agree within 1e-6 h on every equipment. `KNOWN DIFFERENCE`: listed in `open_fdd/data/parity_known_differences.json` "
    "with a reason. `MISMATCH`: not listed (a bug). `SQL ONLY`: no pandas twin. `NO FAULT`: both agree and nothing fired on this dataset.\n\n"
    "**Each rule** has five parts: what the fault means, the condition as an equation with its symbols and SI defaults, the SQL, the pandas twin, and "
    "the result. The result is one summary line, the fault episodes, a 7-day overview and a zoom on the longest episode. Panels show the rule's inputs in SI, "
    "then the pandas lane (blue) and the SQL lane (red), 1 = fault; the light red band marks the episode. All times are UTC.\n\n"
    "**Terms.** *Role*: the meaning of a data point (for example `discharge_air_temperature`), so a rule never depends on a point name. "
    "*Run proof*: evidence that the equipment is really running (a status point, else a command or current); a rule that uses it ignores off time. "
    "*Startup holdoff*: samples right after a start are skipped while the equipment settles. *Confirmation*: how long a condition must hold before it is reported. "
    "*Lane*: the 0/1 line that marks fault samples over time. *Guideline 36 (GL36)*: the ASHRAE guideline for sequences of operation, whose numbered fault conditions FC1 to FC15 several rules follow. "
    "*Mode delay*: Guideline 36 skips the sample right after the fan starts. "
    "*SI*: all values in degC, K (temperature differences), Pa, L/s, kW, kWh, ppm, percent or 0/1.\n\n"
    "**Abbreviations.** AHU: air handling unit. VAV: variable air volume (terminal box). FCU: fan coil unit. CHW: chilled water. HW: hot water. "
    "CW: condenser water. OA: outdoor air. SAT: supply air temperature. SP: setpoint. DX: direct expansion (refrigerant) cooling. "
    "VFD: variable frequency drive. RH: relative humidity. CO2: carbon dioxide. BAS: building automation system. FDD: fault detection and diagnostics.")
DATASET = (
    f"Data: `open_fdd.parity.generate(seed={SEED}, equips={EQUIPS}, days={DAYS}, profile=\"basic\")`, deterministic synthetic SI data, 5-minute samples; "
    "SQL side: `sql/fdd/generated/pack-postgres.json` on Python DuckDB; pandas side: `open_fdd.rules` through `open_fdd.parity.pandas_ref`; "
    "verdict policy: `open_fdd.parity.compare`. Regenerate with `python scripts/gen_parity_notebooks.py` (this file is generated).")


STAMP = ""   # set by --stamp: "<ref> @ <sha>, built <date> UTC"; shown at the top of every notebook and the index


def stamp_line() -> str:
    return f"\n\n<sub>Revision: {STAMP}.</sub>" if STAMP else ""


def fault_notebook(slug, ids, ctx, verdicts):
    title, blurb = FAMILIES[slug]
    firing = [r for r in ids if verdicts[r] not in ("NO FAULT", "SQL ONLY")]
    quiet = [r for r in ids if r not in firing]
    piecewise = [r for r in ids if ctx.math[r]["piecewise"]]
    toc = " · ".join(f"[{r}](#{anchor(f'{r} · {ctx.title(r)}')})" for r in firing)
    cells = [
        new_markdown_cell(f"# {title}: SQL vs pandas\n\n{blurb} {len(ids)} rules: {len(firing)} fire on the test data, {len(quiet)} do not.\n\n"
                          f"{HOW_TO_READ}\n\n<sub>{DATASET}</sub>{stamp_line()}"),
        new_code_cell("import sys\nsys.path.insert(0, \".\")      # examples/notebooks: the plotting helpers\nimport nbhelpers as nb\n\n"
                      f"ds = nb.setup(seed={SEED}, equips={EQUIPS}, days={DAYS}, rules={ids!r})   # generate, load DuckDB, run this family's SQL rules and pandas twins\n"
                      "print(len(ds.history), \"history rows |\", [e[\"equipment_id\"] for e in ds.equipment])"),
        new_markdown_cell("## Scoreboard\n\nFault time is summed over the equipment; the difference is pandas minus SQL."),
        new_code_cell(f"nb.scoreboard({ids!r})"),
    ]
    if firing:
        cells.append(new_markdown_cell(f"## Rules that fire ({len(firing)})\n\n{toc}"))
    for rid in firing:
        cells += [new_markdown_cell(head_cell(ctx, rid)), new_markdown_cell(math_cell(ctx, rid)), new_markdown_cell(sql_cell(ctx, rid)),
                  new_markdown_cell(pandas_cell(rid)), new_code_cell(f"nb.show_rule(\"{rid}\")")]
    if quiet:
        cells.append(new_markdown_cell(
            f"## Rules with no fault on this dataset ({len(quiet)})\n\nThese rules did not fire here, or are SQL-only summaries. Not firing is not evidence that a rule works: "
            "the parity tests in CI also run stress datasets that trigger them. Open a rule for its meaning, equation and code."))
        cells.append(new_code_cell(f"nb.nofault_table({quiet!r})"))
        cells += [new_markdown_cell(quiet_block(ctx, rid)) for rid in quiet]
    return new_notebook(cells=cells, metadata=_meta()), piecewise


def analytics_notebook():
    cov = json.loads((ROOT / "tests/parity/coverage.json").read_text(encoding="utf-8"))["analytics"]
    names = sorted(cov)
    toc = " · ".join(f"[{n}](#{anchor(n)})" for n in names)
    cells = [
        new_markdown_cell(
            "# Analytics queries: SQL vs pandas\n\n"
            "The analytics behind the NF app's charts (box plots, zone band, economizer, motor run hours, ...) are SQL files in `sql/analytics/`, each with a pandas "
            f"twin in `open_fdd/analytics/`. CI proves that both return the same answer. This notebook runs both on the same deterministic synthetic data for all {len(names)} "
            "queries and shows the SQL output next to the pandas output.\n\n"
            "**How to read a query.** A short description, the SQL and the pandas twin in their own cells, then a verdict badge with the comparison note and one figure or "
            "table: SQL is red, pandas is blue (dotted line or x), so a match shows the two drawn on top of each other. All times are UTC.\n\n"
            "<sub>Data: the builders of the CI tests (`tests/test_sql_*.py`), deterministic, loaded by path. Units: SI (degC, K for differences, percent, hours); "
            "legacy API names ending in `_f` carry SI values. SQL: the `sql/analytics/*.sql` text rendered by `open_fdd/analytics/sql_*.py`, on in-process DuckDB or SQLite. "
            "pandas: the twin named in `tests/parity/coverage.json`. Compare: same rows by key, same values within 1e-6. Regenerate with "
            "`python scripts/gen_parity_notebooks.py` (this file is generated).</sub>" + stamp_line()),
        new_code_cell("import sys\nsys.path.insert(0, \".\")      # examples/notebooks: the helpers\nimport analytics_helpers as ah\nah.setup()     # figure style shared with the fault notebooks\nresults = {}"),
        new_markdown_cell("## Scoreboard\n\nOne row per query: rows returned by each side and the verdict."),
        new_code_cell("import json\ncoverage = json.load(open(\"../../tests/parity/coverage.json\"))[\"analytics\"]\nah.scoreboard(sorted(coverage), coverage)"),
        new_markdown_cell("## Stress verdict\n\nThe nightly run (`tests/parity/stress.py --analytics`) repeats every query on the generated parity dataset at 4 and 8 "
                          "equipment, 3 and 7 days, on DuckDB and PostgreSQL. Here the same leg runs at a small size on DuckDB: a verdict and the SQL time per query."),
        new_code_cell("ah.stress_verdict(equips=2, days=2)"),
        new_markdown_cell("## Contents\n\n" + toc),
    ]
    missing = []
    for name in names:
        c = cov[name]
        sql_text = (ROOT / "sql" / "analytics" / f"{name}.sql").read_text(encoding="utf-8")
        first = next((ln.lstrip("- ").strip() for ln in sql_text.splitlines() if ln.startswith("--") and ln.lstrip("- ").strip()), "")
        first = re.sub(r"\s*\((issue|#)[^)]*\)", "", first).rstrip(".")
        cells.append(new_markdown_cell(f"### {name}\n\n{first}.\n\n<sub>Test that runs it in CI: `{c['test']}`.</sub>"))
        cells.append(new_markdown_cell(f"**SQL** · `sql/analytics/{name}.sql`, a template: the `{{...}}` placeholders are filled by the `render_*` function in "
                                       f"`open_fdd/analytics/sql_*.py` (site, points, window), which is what runs.\n\n{fence('sql', sql_text)}"))
        mod, fn = c["pandas"].split(":")
        try:
            obj = getattr(importlib.import_module(mod), fn)
            lines, start = inspect.getsourcelines(obj)
            cells.append(new_markdown_cell(f"**pandas** · twin `{mod}.{fn}`, `{rel(inspect.getsourcefile(obj))}:{start}`\n\n{fence('python', ''.join(lines))}"))
        except Exception as exc:  # noqa: BLE001
            missing.append(f"{name}: {exc}")
            cells.append(new_markdown_cell(f"**pandas** · twin `{c['pandas']}` could not be resolved ({exc})."))
        cells.append(new_code_cell(f"results[\"{name}\"] = ah.show_analytic(\"{name}\")"))
    cells += [new_markdown_cell("## Summary"),
              new_code_cell("print(sum(results.values()), \"of\", len(results), \"queries MATCH\")\n"
                            "[k for k, v in results.items() if not v]      # empty list = all match")]
    return new_notebook(cells=cells, metadata=_meta()), missing


def _meta():
    return {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"}}


def execute(nb, timeout: int):
    from nbconvert.preprocessors import ExecutePreprocessor

    ep = ExecutePreprocessor(timeout=timeout, kernel_name="python3", allow_errors=False)
    ep.preprocess(nb, {"metadata": {"path": str(NB_SRC)}})
    return nb


def write_index(out: Path, fam, verdicts, n_analytics: int):
    def label(v):
        return "SQL only" if v == "SQL ONLY" else v.capitalize()

    rows = []
    for slug, (title, blurb) in FAMILIES.items():
        c = Counter(verdicts[r] for r in fam[slug])
        counts = " · ".join(f"{label(v)} {c[v]}" for v in VERDICTS if c[v])
        rows.append(f"| [{title}]({PUBLISHED}{fname(slug)}) | {len(fam[slug])} | {counts} | {blurb} |")
    rows.append(f"| [Analytics queries]({PUBLISHED}{ANALYTICS_FILE}) | {n_analytics} | each query shows its own verdict | "
                "The SQL analytics of the charts (box plots, zone band, economizer, run hours, anomaly screen) against their pandas twins. |")
    tot = Counter(verdicts.values())
    text = (
        "# Open-FDD parity notebooks\n\n"
        "The SQL rule pack and the pandas rules return the same answer on the same synthetic SI data. One notebook per rule family, plus one for the analytics. "
        "Each rule shows what the fault means, its equation, the SQL, the pandas code and a plot of both results.\n\n"
        "| Notebook | Rules | Verdicts | What it covers |\n|---|---|---|---|\n" + "\n".join(rows) + "\n\n"
        f"All {sum(tot.values())} fault rules: " + " · ".join(f"{label(v)} {tot[v]}" for v in VERDICTS if tot[v]) + ".\n\n"
        "`Match`: fault hours agree within 1e-6 h. `Known difference`: listed with a reason in `open_fdd/data/parity_known_differences.json`. `Mismatch`: a bug. "
        "`SQL only`: no pandas twin. `No fault`: both agree and nothing fired on the test data.\n\n"
        "Rebuilt by the workflow `parity-notebooks.yml` (`scripts/gen_parity_notebooks.py`) on every push to `master` or `release/**` that changes the rules, "
        "the parity code or the notebook code, and on every `v*` tag; this branch is rewritten on every run." + stamp_line() + "\n")
    (out / "README.md").write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "build" / "notebooks"), help="output directory (default build/notebooks, git-ignored)")
    ap.add_argument("--no-execute", action="store_true", help="write the cells only, without running them")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds allowed per cell")
    ap.add_argument("--only", default="all", help="one family slug (" + ", ".join(FAMILIES) + "), `analytics`, or `all` (default)")
    ap.add_argument("--stamp", default="", help="revision text shown at the top of each notebook and the index")
    ap.add_argument("--jobs", type=int, default=1, help="notebooks executed in parallel")
    args = ap.parse_args()
    if args.only not in (*FAMILIES, "analytics", "all"):
        ap.error(f"--only: one of {', '.join(FAMILIES)}, analytics, all")
    global STAMP
    STAMP = args.stamp
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    ctx = Ctx()
    fam = family_rules(ctx.pack["rules"])
    missing_math = sorted(set(ctx.pack["rules"]) - set(ctx.math))
    if missing_math:
        raise SystemExit(f"no text in examples/notebooks/rule_math_*.py for {missing_math}")
    for rid, m in ctx.math.items():     # every symbol list names only real tuning parameters
        for w in m["where"]:
            if len(w) > 2 and w[2] not in ctx.tuning.get(rid, {}).get("parameters", {}):
                raise SystemExit(f"{rid}: parameter {w[2]!r} is not in sql/fdd/tuning_catalog.json")

    wanted = list(FAMILIES) if args.only == "all" else [] if args.only == "analytics" else [args.only]
    builds, verdicts = [], {}
    if wanted:
        import nbhelpers as nbh   # the helpers the notebooks import; used here to classify the rules
        ids = sorted(ctx.pack["rules"]) if args.only == "all" else fam[args.only]
        print(f"running {len(ids)} rule(s) once to decide which fire ...", flush=True)
        nbh.setup(seed=SEED, equips=EQUIPS, days=DAYS, rules=ids)
        verdicts = {r: nbh.verdict(r) for r in ids}
        for slug in wanted:
            nb, pw = fault_notebook(slug, fam[slug], ctx, verdicts)
            builds.append((fname(slug), nb, f"piecewise conditions: {pw}" if pw else ""))
    if args.only in ("all", "analytics"):
        nb, missing = analytics_notebook()
        builds.append((ANALYTICS_FILE, nb, f"no pandas source for {missing}" if missing else ""))

    def finish(item):
        name, nb, note = item
        t0 = time.time()
        if not args.no_execute:
            execute(nb, args.timeout)
        nbformat.validate(nb)
        nbformat.write(nb, out / name)
        print(f"{name}: {len(nb.cells)} cells, {(out / name).stat().st_size / 1e6:.2f} MB, {time.time() - t0:.0f} s" + (f" ({note})" if note else ""), flush=True)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(finish, builds))
    if args.only == "all":
        write_index(out, fam, verdicts, len(json.loads((ROOT / "tests/parity/coverage.json").read_text(encoding="utf-8"))["analytics"]))
        print("README.md: index written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
