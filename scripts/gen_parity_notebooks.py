#!/usr/bin/env python3
"""Build the parity notebooks (pandas vs SQL, with plots): one per fault-rule family plus one for the analytics queries.

    python scripts/gen_parity_notebooks.py                       # build + execute everything into build/notebooks (git-ignored)
    python scripts/gen_parity_notebooks.py --only vav            # one family notebook (see FAMILIES), or `analytics`, or `all`
    python scripts/gen_parity_notebooks.py --no-execute          # cells only, no outputs
    python scripts/gen_parity_notebooks.py --out /tmp/nb --jobs 3

Each notebook is short and self-contained: a ``%pip install "open-fdd[notebook]>=4.6.1"`` cell (skipped when this script executes against the checkout), ``from open_fdd import notebook as nb``, then per
rule the math, the SQL, the pandas twin, ``r.compare(data)``, the plot and the verdict, all from the package API
(``open_fdd/notebook/``). No repo path, no ``sys.path`` edit: a notebook runs on Kaggle, Colab or any environment with the package.
The text of each rule (description, equation, symbols, SQL gating) is in ``open_fdd/notebook/rule_math*.py``; the defaults and
units in the symbol lists are read from the tuning catalog. The generator's self-checks (``self_checks``) stop it when a gating text
disagrees with the SQL, a pack rule is in no family or in two, a symbol names an unknown tuning parameter, an ``unused(...)`` note names a key the SQL reads, or an analytics query
has no twin or plot. With ``--only all`` (the default) an index ``README.md`` is written next to the notebooks. Needs the
``notebook`` extra (pandas, duckdb, matplotlib, IPython), nbformat, nbconvert and ipykernel. ``.github/workflows/parity-notebooks.yml``
publishes the notebooks to the ``notebooks`` branch; ``tests/test_notebooks.py`` builds them without executing on every PR.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))      # this checkout wins over an installed open_fdd (the build and its kernels run on this code)

import nbformat  # noqa: E402
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook  # noqa: E402

SEED, EQUIPS, DAYS, PROFILE = 0, 4, 7, "inject"
PUBLISHED = "https://github.com/bbartling/open-fdd/blob/notebooks/"
VERDICTS = ["MATCH", "KNOWN DIFFERENCE", "MISMATCH", "SQL ONLY", "NO FAULT", "PANDAS ERROR", "SQL ERROR", "NOT COMPARED"]
OK_VERDICTS = {"MATCH", "NO FAULT", "KNOWN DIFFERENCE", "SQL ONLY"}      # any other verdict fails the build
INSTALL_NOTE = (
    "**Install.** Version **4.6.1** of `open-fdd[notebook]` ships with this Open-FDD release (PyPI pin below). "
    "Until that version is on PyPI, use a checkout of this repository instead: `pip install -e \".[notebook]\"` "
    "and skip the `%pip` cell."
)
INSTALL = '%pip install -q "open-fdd[notebook]>=4.6.1"\n'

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
    (r"ECON-", "ahu-economizer"), (r"VAV-", "vav"), (r"ZONE-(CO2|RH|TEMP)", "vav"),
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
                     "and describe it in open_fdd/notebook/rule_math_*.py")


def family_rules(pack_ids) -> dict[str, list[str]]:
    fam: dict[str, list[str]] = {slug: [] for slug in FAMILIES}
    for rid in sorted(pack_ids):
        fam[family_of(rid)].append(rid)
    assert sorted(r for v in fam.values() for r in v) == sorted(pack_ids), "every pack rule must be in exactly one family"
    empty = [s for s, v in fam.items() if not v]
    if empty:
        raise SystemExit(f"families with no rule: {empty}")
    return fam


def unused_note_problems() -> list[str]:
    """An ``unused(...)`` note may not name a tuning key whose placeholder ({{KEY}} in the SQL) the rule's SQL template reads."""
    from open_fdd.notebook import _data
    from open_fdd.notebook.rule_math import MATH

    tun, rules, out = _data.tuning(), _data.pack()["rule_tuning_templates"]["rules"], []   # the templates keep the {{PLACEHOLDER}} tokens
    for rid, m in MATH.items():
        hit = re.search(r"also lists (.+?) for this rule; the SQL does not use", m.get("note", ""))
        if not hit or rid not in rules:
            continue
        for key in re.findall(r"`([^`]+)`", hit[1]):
            ph = tun.get(rid, {}).get("parameters", {}).get(key, {}).get("sql_placeholder")
            if ph and "{{" + ph + "}}" in rules[rid]["sql"]:
                out.append(f"{rid}: the note says the SQL does not use `{key}`, but the SQL template reads {{{{{ph}}}}}")
    return out


def self_checks() -> dict[str, list[str]]:
    """Stop (SystemExit) when the notebook text, the families or the analytics list disagree with the shipped code. Returns the families."""
    from open_fdd.notebook import _data, text
    from open_fdd.notebook.analytics import PLOTS, TWINS

    problems = text.gate_problems() + text.text_problems() + unused_note_problems()
    fam = family_rules(_data.rule_ids())
    names = set(_data.analytics_names())
    problems += [f"analytics query {n}: no pandas twin or no plot in open_fdd/notebook/analytics.py" for n in sorted(names ^ set(TWINS)) + sorted(names ^ set(PLOTS))]
    cov = ROOT / "tests" / "parity" / "coverage.json"
    if cov.is_file():     # a checkout: the twins shown must be the ones the parity coverage names
        listed = {k: v["pandas"] for k, v in json.loads(cov.read_text(encoding="utf-8"))["analytics"].items()}
        problems += [f"analytics twin of {k}: notebook {TWINS.get(k)} vs tests/parity/coverage.json {v}" for k, v in listed.items() if TWINS.get(k) != v]
    if problems:
        raise SystemExit("notebook self-check failed:\n  " + "\n  ".join(problems))
    return fam


def fname(slug: str) -> str:
    return f"faults_{slug.replace('-', '_')}.ipynb"


ANALYTICS_FILE = "analytics_sql_vs_pandas.ipynb"


# ----------------------------------------------------------------------------------------------------------------------
# markdown pieces
# ----------------------------------------------------------------------------------------------------------------------

def anchor(text: str) -> str:
    """GitHub heading slug: lowercase, punctuation other than hyphen and underscore dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")


TEXTBOOK_FAULT_RULES = frozenset(
    {
        "ECON-1",
        "FC7",
        "CHW-1",
        "CHW-2",
        "CHW-3",
        "CHW-4",
        "CHW-NOLOAD-1",
    }
)
TEXTBOOK_ANALYTICS = frozenset(
    {"zone_satisfied_fraction", "motor_weekly_runtime", "mech_cooling_oat_bins"}
)

# Collapsed HTML appendix after plots (fault: full pack SQL; analytics: includes expanded).
_FAULT_EXPANDED_APPENDIX = (
    "import html\n"
    "display(HTML(\n"
    '    "<details><summary><strong>Expanded SQL</strong> (engine appendix)</summary>"\n'
    '    f\'<pre style="white-space:pre-wrap">{html.escape(str(r.sql))}</pre></details>\'\n'
    "))\n"
)
def _analytics_expanded_appendix(name: str) -> str:
    return (
        "import html\n"
        "from importlib.resources import files\n"
        "from open_fdd.analytics.template_expand import expand_includes\n"
        f"_tpl = files('open_fdd').joinpath('data/{name}.sql').read_text(encoding='utf-8')\n"
        f"_exp = expand_includes(_tpl, '{name}.sql')\n"
        "display(HTML(\n"
        '    "<details><summary><strong>Expanded SQL</strong> (fragments inlined)</summary>"\n'
        '    f\'<pre style="white-space:pre-wrap">{html.escape(_exp)}</pre></details>\'\n'
        "))\n"
    )

HOW_TO_READ = (
    "**Verdicts.** `MATCH`: fault hours agree within 1e-6 h on every equipment. `KNOWN DIFFERENCE`: listed in `open_fdd/data/parity_known_differences.json` "
    "with a reason. `MISMATCH`: not listed (a bug). `SQL ONLY`: no pandas twin. `NO FAULT`: both agree and nothing fired on this dataset.\n\n"
    "**Each rule** has the same parts: what the fault means, the condition as an equation with its symbols and SI defaults, a two-column **SQL algorithm view** "
    "(for most rules, SQL expanded inline with tuning defaults as named literals; ECON-1, FC7, and CHW-1 show short authored SQL with ``{{> }}`` includes beside the inline pandas twin). After the plot, a collapsed **Expanded SQL** appendix shows the engine SQL. The comparison (verdict and fault time; engines run expanded pack SQL) "
    "and a plot saved as ``image/png``. Data use the ``inject`` profile (4 equipment, 7 days) so every rule fires and lanes draw. The plot shows the episode table, an overview of the whole dataset and a zoom on the longest episode: "
    "panels show the rule's inputs in SI, then the pandas lane (blue) and the SQL lane (red), 1 = fault; the light red band marks the episode. All times are UTC.\n\n"
    "**Terms.** *Role*: the meaning of a data point (for example `discharge_air_temperature`), so a rule never depends on a point name. "
    "*Run proof*: evidence that the equipment is really running (a status point, else a command or current); a rule that uses it ignores off time. "
    "*Startup holdoff*: samples right after a start are skipped while the equipment settles. *Confirmation*: how long a condition must hold before it is reported. "
    "*Lane*: the 0/1 line that marks fault samples over time. *Guideline 36 (GL36)*: the ASHRAE guideline for sequences of operation, whose numbered fault conditions FC1 to FC15 several rules follow. "
    "*Mode delay*: Guideline 36 skips the sample right after the fan starts. "
    "*SI*: all values in degC, K (temperature differences), Pa, L/s, kW, kWh, ppm, percent or 0/1.\n\n"
    "**Abbreviations.** AHU: air handling unit. VAV: variable air volume (terminal box). FCU: fan coil unit. CHW: chilled water. HW: hot water. "
    "CW: condenser water. OA: outdoor air. SAT: supply air temperature. SP: setpoint. DX: direct expansion (refrigerant) cooling. "
    "VFD: variable frequency drive. RH: relative humidity. CO2: carbon dioxide. BAS: building automation system. FDD: fault detection and diagnostics.")

STAMP = ""   # set by --stamp: "<ref> @ <sha>, built <date> UTC"; shown at the top of every notebook and the index


def stamp_line() -> str:
    return f"\n\n<sub>Revision: {STAMP}.</sub>" if STAMP else ""


def _meta():
    return {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"}}


def head_md(rule) -> str:
    """The heading of a rule section: id, name, what it means, which equipment and roles it reads."""
    kinds = ", ".join(rule.equipment_kinds) or "any equipment"
    roles = ", ".join(f"`{r}`" for r in rule.required_roles)
    nopt = len(rule.optional_roles)
    if roles:
        reads = f"Required roles: {roles}" + (f" (and {nopt} optional)" if nopt else "")
    else:
        reads = f"Optional roles only ({nopt})" if nopt else "No required roles"
    return f"### {rule.id} · {rule.title}\n\n{rule.why}\n\n<sub>Equipment: {kinds}. {reads}.</sub>"


def fault_notebook(slug, ids):
    from open_fdd import notebook as nb

    title, blurb = FAMILIES[slug]
    rules = [nb.rule(r) for r in ids]
    toc = " · ".join(f"[{r.id}](#{anchor(f'{r.id} · {r.title}')})" for r in rules)
    cells = [
        new_markdown_cell(f"# {title}: SQL vs pandas\n\n{blurb} {len(ids)} rules. Each one runs as SQL (DuckDB, the same text Timescale runs) and as pandas "
                          f"on the same deterministic synthetic SI data, and the two answers are compared.{stamp_line()}\n\n"
                          f"## Contents\n\n[Setup](#setup) · [Scoreboard](#scoreboard) · [How to read a rule](#how-to-read-a-rule) · {toc}"),
        new_markdown_cell(INSTALL_NOTE),
        new_code_cell(INSTALL),
        new_markdown_cell("## Setup\n\n`open_fdd.notebook` loads the SQL pack, the rule text and the pandas rules from the installed package. "
                          "`nb.dataset` generates the data: the same arguments always give the same data."),
        new_code_cell(
            f"from open_fdd import notebook as nb\n%matplotlib inline\n\n"
            f"data = nb.dataset(equips={EQUIPS}, days={DAYS}, seed={SEED}, profile={PROFILE!r})   # inject: every rule fires for plots\ndata"
        ),
        new_markdown_cell("## Scoreboard\n\nFault time is summed over the equipment; the difference is pandas minus SQL."),
        new_code_cell(f"nb.scoreboard({ids!r}, data)"),
        new_markdown_cell("## How to read a rule\n\n" + HOW_TO_READ),
        new_markdown_cell("## Rules"),
    ]
    for r in rules:
        cells.append(new_markdown_cell(head_md(r)))
        appendix = _FAULT_EXPANDED_APPENDIX if r.id in TEXTBOOK_FAULT_RULES else ""
        cells.append(new_code_cell(
            f'r = nb.rule("{r.id}")\n'
            "from IPython.display import display, HTML\n"
            "display(r.math)\n"
            "r.side_by_side()      # short authored SQL + inline pandas twin\n"
            "res = r.compare(data)      # engines run expanded SQL\n"
            "display(res)\n"
            "res.plot()      # signals and SQL/pandas fault lanes (saved as image/png when executed)\n"
            f"{appendix}"
        ))
    return new_notebook(cells=cells, metadata=_meta())


def analytics_notebook():
    from open_fdd import notebook as nb

    names = nb.analytics_names()
    toc = " · ".join(f"[{n}](#{anchor(n)})" for n in names)
    cells = [
        new_markdown_cell(
            "# Analytics queries: SQL vs pandas\n\n"
            "The analytics behind the NF app's charts (box plots, zone band, economizer, motor run hours, ...) are SQL queries, each with a pandas "
            f"twin in `open_fdd.analytics`. CI proves that both return the same answer. This notebook runs both on the same deterministic synthetic data for all {len(names)} "
            "queries and shows the SQL output next to the pandas output.\n\n"
            "**How to read a query.** A short description, the SQL and the pandas twin, then a verdict badge with the comparison note and one figure or "
            "table: SQL is red, pandas is blue (dotted line or x), so a match shows the two drawn on top of each other. All times are UTC. "
            "Units are SI (degC, K for differences, percent, hours); legacy API names ending in `_f` carry SI values. "
            "Compare: the same rows by key and the same values within the tolerance of the parity tests." + stamp_line() +
            f"\n\n## Contents\n\n[Setup](#setup) · [Stress verdict](#stress-verdict) · [Scoreboard](#scoreboard) · {toc}"),
        new_markdown_cell(INSTALL_NOTE),
        new_code_cell(INSTALL),
        new_markdown_cell("## Setup\n\n`nb.dataset` generates deterministic synthetic SI data; the queries read it as the NF app's core tables "
                          "(`fdd.point`, `fdd.input_sample`) on in-process DuckDB."),
        new_code_cell(
            f"from IPython.display import display, HTML\n"
            f"from open_fdd import notebook as nb\n%matplotlib inline\n\n"
            f"data = nb.dataset(equips={EQUIPS}, days={DAYS}, seed={SEED}, profile={PROFILE!r})   # inject: every rule fires for plots\ndata"
        ),
        new_markdown_cell("## Stress verdict\n\nThe nightly run (`tests/parity/stress.py --analytics`) repeats every query on the generated parity dataset at 4 and 8 "
                          "equipment, 3 and 7 days, on DuckDB and PostgreSQL. Here the same leg runs at a small size on DuckDB: a verdict and the SQL time per query."),
        new_code_cell("rep = nb.analytics_stress(equips=2, days=2)"),
        new_markdown_cell("## Scoreboard\n\nOne row per query: rows returned by each side and the verdict."),
        new_code_cell("nb.analytics_scoreboard(data=data)"),
        new_markdown_cell("## Queries"),
    ]
    for name in names:
        q = nb.analytics(name)
        cells.append(new_markdown_cell(f"### {name}\n\n{q.description}."))
        cells.append(new_code_cell(f'q = nb.analytics("{name}")\nq.sql      # a template: the {{...}} placeholders are filled by the render_* function in open_fdd.analytics'))
        cells.append(new_code_cell(f"q.pandas_source      # the pandas twin, {q.pandas_name}"))
        cells.append(new_code_cell("res = q.compare(data)      # SQL (DuckDB) and pandas on the same data\nres                       # the verdict"))
        plot_cell = "res.plot()"
        if name in TEXTBOOK_ANALYTICS:
            plot_cell += "\n" + _analytics_expanded_appendix(name)
        cells.append(new_code_cell(plot_cell))
    cells += [new_markdown_cell("## Summary"),
              new_code_cell("results = {n: nb.analytics(n).compare(data).ok for n in nb.analytics_names()}\n"
                            "print(sum(results.values()), \"of\", len(results), \"queries MATCH\")\n"
                            "[k for k, v in results.items() if not v]      # empty list = all match")]
    return new_notebook(cells=cells, metadata=_meta())


def build_all(only: str = "all") -> list[tuple[str, object]]:
    """The notebooks to write: ``[(file name, notebook)]`` (cells only, not executed)."""
    fam = self_checks()
    wanted = list(FAMILIES) if only == "all" else [] if only == "analytics" else [only]
    builds = [(fname(slug), fault_notebook(slug, fam[slug])) for slug in wanted]
    if only in ("all", "analytics"):
        builds.append((ANALYTICS_FILE, analytics_notebook()))
    return builds


def execute(nb, timeout: int, cwd: Path):
    """Run the cells in a kernel. The install cell is not run: the kernel already runs this checkout (PYTHONPATH), and a pip
    install of the released package must not replace it. Its text stays in the written notebook."""
    from nbconvert.preprocessors import ExecutePreprocessor

    skipped = [(c, c.source) for c in nb.cells if c.cell_type == "code" and c.source.lstrip().startswith("%pip")]
    for c, _ in skipped:
        c.source = "pass   # the generator builds against this checkout; the published install cell is not run here"
    try:
        ExecutePreprocessor(timeout=timeout, kernel_name="python3", allow_errors=False).preprocess(nb, {"metadata": {"path": str(cwd)}})
    finally:
        for c, src in skipped:
            c.source = src
    return nb


def write_index(out: Path, fam, verdicts, n_analytics: int):
    def label(v):
        return "SQL only" if v == "SQL ONLY" else v.capitalize()

    rows = []
    for slug, (title, blurb) in FAMILIES.items():
        if verdicts:
            c = Counter(verdicts[r] for r in fam[slug])
            counts = " · ".join(f"{label(v)} {c[v]}" for v in VERDICTS if c[v])
        else:
            counts = "not executed"
        rows.append(f"| [{title}]({PUBLISHED}{fname(slug)}) | {len(fam[slug])} | {counts} | {blurb} |")
    rows.append(f"| [Analytics queries]({PUBLISHED}{ANALYTICS_FILE}) | {n_analytics} | each query shows its own verdict | "
                "The SQL analytics of the charts (box plots, zone band, economizer, run hours, anomaly screen) against their pandas twins. |")
    tot = Counter(verdicts.values()) if verdicts else Counter()
    totals = (f"All {sum(tot.values())} fault rules: " + " · ".join(f"{label(v)} {tot[v]}" for v in VERDICTS if tot[v]) + ".\n\n") if verdicts else ""
    text = (
        "# Open-FDD parity notebooks\n\n"
        "The SQL rule pack and the pandas rules return the same answer on the same synthetic SI data. One notebook per rule family, plus one for the analytics. "
        "Each rule shows what the fault means, its equation, the SQL, the pandas code and a plot of both results.\n\n"
        "Every notebook installs the package (`pip install \"open-fdd[notebook]>=4.6.1\"`; until that PyPI release, use `pip install -e \".[notebook]\"` from a checkout) "
        "and uses only `from open_fdd import notebook as nb`: "
        "it runs on Kaggle, Colab or a laptop without a checkout.\n\n"
        "| Notebook | Rules | Verdicts | What it covers |\n|---|---|---|---|\n" + "\n".join(rows) + "\n\n" + totals +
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
    os.environ["MPLBACKEND"] = "module://matplotlib_inline.backend_inline" if not args.no_execute else "Agg"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    builds = build_all(args.only)
    print(f"built {len(builds)} notebook(s) in {time.time() - t0:.1f} s", flush=True)

    verdicts = {}
    if not args.no_execute:
        os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (str(ROOT), os.environ.get("PYTHONPATH", "")) if p)   # the kernels run this checkout
        if args.only == "all":
            from open_fdd import notebook as nb

            print("running every rule once for the index ...", flush=True)
            data = nb.dataset(equips=EQUIPS, days=DAYS, seed=SEED, profile=PROFILE)
            frame = nb.scoreboard_frame(None, data)
            verdicts = dict(zip(frame["Rule"], frame["Verdict"]))

    def finish(item):
        name, notebook = item
        t = time.time()
        if not args.no_execute:
            execute(notebook, args.timeout, out)
        nbformat.validate(notebook)
        nbformat.write(notebook, out / name)
        print(f"{name}: {len(notebook.cells)} cells, {(out / name).stat().st_size / 1e6:.2f} MB, {time.time() - t:.0f} s", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(finish, builds))
    if args.only == "all":
        from open_fdd.notebook import _data

        write_index(out, family_rules(_data.rule_ids()), verdicts, len(_data.analytics_names()))
        print("README.md: index written")
        bad = {r: v for r, v in verdicts.items() if v not in OK_VERDICTS}
        if bad:
            print("rules with a verdict that fails the build: " + ", ".join(f"{r} ({v})" for r, v in sorted(bad.items())), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
