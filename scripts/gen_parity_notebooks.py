#!/usr/bin/env python3
"""Build the parity notebooks (SQL, DataFusion, and pandas side by side, with plots).

    python scripts/gen_parity_notebooks.py --out examples/notebooks --jobs 3   # per-release regen (execute + commit)
    python scripts/gen_parity_notebooks.py --only vav
    python scripts/gen_parity_notebooks.py --no-execute

Each notebook installs ``open-fdd[notebook]``, uses ``from open_fdd import notebook as nb``, and shows every rule's description,
equation, **SQL**, **DataFusion**, and **pandas** in markdown fenced blocks (inline pandas; SQL fragments and shared helpers in
appendices), then parity ``compare`` and ``plot``. Committed copies live under ``examples/notebooks/``; ``tests/test_notebooks.py``
checks drift and master-only GitHub links. Full execute also runs in ``.github/workflows/parity-notebooks.yml``.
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
VERDICTS = ["MATCH", "KNOWN DIFFERENCE", "MISMATCH", "SQL ONLY", "NO FAULT", "PANDAS ERROR", "SQL ERROR", "NOT COMPARED"]
OK_VERDICTS = {"MATCH", "NO FAULT", "KNOWN DIFFERENCE", "SQL ONLY"}      # any other verdict fails the build
STAMP = ""


def _pypi_pin() -> str:
    from open_fdd.version import package_version

    return package_version()


def install_note() -> str:
    pin = _pypi_pin()
    return (
        f"**Install (before the check cell).** This release candidate needs **open-fdd {pin}** built from the matching "
        f"checkout or a local wheel — a published PyPI wheel older than this line may not ship `notebook.datafusion_coverage`.\n\n"
        f"From the repo root: `pip install -e \".[notebook,datafusion]\"` or "
        f"`pip install ./dist/open_fdd-{pin}-py3-none-any.whl[notebook,datafusion]` after `python -m build`.\n\n"
        f"The code cell below only **checks** the runtime; it does not download from PyPI. Switch to a `%pip` pin once a "
        f"compatible wheel is published."
    )


def install_cell() -> str:
    return (
        "from open_fdd.notebook.bootstrap import ensure_notebook_runtime\n"
        "ensure_notebook_runtime()      # raises with install instructions when the build is wrong\n"
    )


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


TEXTBOOK_FAULT_RULES = frozenset({"ECON-1", "FC7", "CHW-1"})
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
    from open_fdd.notebook import source_blocks as sb

    if sb.analytics_authored_inline(name):
        return ""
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
    "**Each rule** has the same parts: what the fault means, the condition as an equation with its symbols and SI defaults. Textbook pilots (ECON-1, FC7, CHW-1) "
    "use a two-column **SQL algorithm view**: short authored SQL with ``{{> }}`` includes beside the inline pandas twin, then a collapsed **Expanded SQL** appendix. "
    "Other rules show **SQL** (full authored template when the textbook manifest marks the rule compliant; otherwise a rollout note), **DataFusion**, and **pandas**, "
    "then a collapsed **Expanded SQL** appendix with pack SQL for execution. "
    "The **parity run** compares pandas, DuckDB SQL, and DataFusion when ``open-fdd[datafusion]`` is installed; a passing verdict requires all installed legs to agree. "
    "Each rule ends with a plot saved as ``image/png``. Data use the ``inject`` profile (4 equipment, 7 days). The plot shows inputs in SI, then fault lanes "
    "(pandas blue, DuckDB red, DataFusion green when installed). All times are UTC.\n\n"
    "**Terms.** *Role*: the meaning of a data point (for example `discharge_air_temperature`), so a rule never depends on a point name. "
    "*Run proof*: evidence that the equipment is really running (a status point, else a command or current); a rule that uses it ignores off time. "
    "*Startup holdoff*: samples right after a start are skipped while the equipment settles. *Confirmation*: how long a condition must hold before it is reported. "
    "*Lane*: the 0/1 line that marks fault samples over time. *Guideline 36 (GL36)*: the ASHRAE guideline for sequences of operation, whose numbered fault conditions FC1 to FC15 several rules follow. "
    "*Mode delay*: Guideline 36 skips the sample right after the fan starts. "
    "*SI*: all values in degC, K (temperature differences), Pa, L/s, kW, kWh, ppm, percent or 0/1.\n\n"
    "**Abbreviations.** AHU: air handling unit. VAV: variable air volume (terminal box). FCU: fan coil unit. CHW: chilled water. HW: hot water. "
    "CW: condenser water. OA: outdoor air. SAT: supply air temperature. SP: setpoint. DX: direct expansion (refrigerant) cooling. "
    "VFD: variable frequency drive. RH: relative humidity. CO2: carbon dioxide. BAS: building automation system. FDD: fault detection and diagnostics.")


def stamp_line() -> str:
    return f"\n\n<sub>Package: {STAMP}.</sub>" if STAMP else ""


def default_stamp() -> str:
    from open_fdd.version import app_version, package_version

    app = app_version()
    return f"open-fdd {package_version()}" + (f" · NF app {app}" if app else "")


def _meta():
    return {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"}}


def notebook_nav(*, current_slug: str | None = None, analytics: bool = False) -> str:
    """Cross-links between the index README, fault-family notebooks, and analytics."""
    parts = ["[Index](README.md)"]
    for slug, (title, _) in FAMILIES.items():
        if slug == current_slug:
            parts.append(f"**{title}**")
        else:
            parts.append(f"[{title}]({fname(slug)})")
    if analytics:
        parts.append(f"**Analytics**")
    else:
        parts.append(f"[Analytics]({ANALYTICS_FILE})")
    return " · ".join(parts)


def fenced(lang: str, body: str) -> str:
    return f"```{lang}\n{body.rstrip()}\n```"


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


def rule_section_cells(rule, shared_pandas: set[str]):
    from open_fdd.notebook import source_blocks as sb
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

    cells = [
        new_markdown_cell(head_md(rule)),
        new_markdown_cell(rule.math.markdown()),
        new_markdown_cell(sb.sql_section_markdown(rule.id, appendix_anchor=anchor(f"authored-{rule.id}"))),
        new_markdown_cell(sb.datafusion_section_markdown(rule.id, appendix_anchor=anchor(f"df-{rule.id}"))),
    ]
    py, refs = sb.pandas_notebook_block(rule.id)
    shared_pandas.update(refs)
    if py:
        cells.append(new_markdown_cell("#### pandas\n\n" + fenced("python", py)))
    else:
        if rule.id in METRIC_RULE_IDS:
            cells.append(new_markdown_cell("#### pandas\n\n" + fenced("python", py or "# metric twin (see open_fdd.notebook.metric_twins)")))
        else:
            cells.append(new_markdown_cell("#### pandas\n\n*SQL only — no pandas twin.*"))
    run_cell = (
        f'r = nb.rule("{rule.id}")\n'
        "from IPython.display import display\n"
        "res = r.compare(data)      # DuckDB + pandas (+ DataFusion when installed)\n"
        "display(res)\n"
    )
    if rule.id in METRIC_RULE_IDS:
        run_cell += "# metric rule: parity is on numeric outputs, not fault lanes\n"
    else:
        run_cell += "res.plot()      # signals and SQL/pandas fault lanes (saved as image/png when executed)\n"
    run_cell += _FAULT_EXPANDED_APPENDIX
    cells.append(new_code_cell(run_cell))
    return cells


def appendix_cells(rule_ids: list[str], shared_pandas: set[str]):
    from open_fdd.notebook import source_blocks as sb

    cells = []
    frag_names = sb.collect_fragment_names(rule_ids)
    if frag_names:
        links = " · ".join(f"[{n}](#{anchor(n)})" for n in frag_names)
        cells.append(new_markdown_cell(f"## SQL fragments\n\nNamed bodies included from the rules above. {links}"))
        for name in frag_names:
            cells.append(new_markdown_cell(f"### {name}\n\n" + fenced("sql", sb.fragment_block(name))))
    appendix = sb.pandas_appendix_blocks(shared_pandas)
    if appendix:
        links = " · ".join(f"[{n}](#{anchor(n)})" for n, _ in appendix)
        cells.append(new_markdown_cell(f"## Shared pandas helpers\n\n{links}"))
        for name, src in appendix:
            cells.append(new_markdown_cell(f"### {name}\n\n" + fenced("python", src)))
    df_appendix = sb.collect_datafusion_appendix(rule_ids)
    if df_appendix:
        links = " · ".join(f"[{rid}](#{anchor('df-' + rid)})" for rid, _ in df_appendix)
        cells.append(new_markdown_cell(f"## DataFusion appendix\n\nFull DataFusion-prepared pack SQL for truncated blocks above. {links}"))
        for rid, src in df_appendix:
            cells.append(new_markdown_cell(f"### df-{rid}\n\n" + fenced("sql", src)))
    return cells


def fault_notebook(slug, ids):
    from open_fdd import notebook as nb
    from open_fdd.notebook import source_blocks as sb

    title, blurb = FAMILIES[slug]
    rules = [nb.rule(r) for r in ids]
    toc_rules = " · ".join(f"[{r.id}](#{anchor(f'{r.id} · {r.title}')})" for r in rules)
    extra = (
        "[SQL fragments](#sql-fragments) · [Shared pandas helpers](#shared-pandas-helpers) · "
        "[DataFusion appendix](#datafusion-appendix)"
    )
    cells = [
        new_markdown_cell(
            f"# {title}: SQL, DataFusion, and pandas\n\n{notebook_nav(current_slug=slug)}\n\n{blurb} {len(ids)} rules. Each one shows authored SQL, "
            f"the DataFusion-prepared pack SQL, and the inlined pandas twin, then runs pandas, DuckDB, and DataFusion (when installed) on the same deterministic "
            f"synthetic SI data.{stamp_line()}\n\n"
            f"## Contents\n\n[Setup](#setup) · [Scoreboard](#scoreboard) · [DataFusion coverage](#datafusion-coverage) · [How to read a rule](#how-to-read-a-rule) · {toc_rules} · {extra}"
        ),
        new_markdown_cell(install_note()),
        new_code_cell(install_cell()),
        new_markdown_cell("## Setup\n\n`open_fdd.notebook` loads the SQL pack, the rule text and the pandas rules from the installed package. "
                          "`nb.dataset` generates the data: the same arguments always give the same data."),
        new_code_cell(
            f"from open_fdd import notebook as nb\nfrom IPython.display import display, HTML\n%matplotlib inline\n\n"
            f"data = nb.dataset(equips={EQUIPS}, days={DAYS}, seed={SEED}, profile={PROFILE!r})   # inject: every rule fires for plots\ndata"
        ),
        new_markdown_cell(sb.datafusion_preparation_markdown(ids[0])),
        new_markdown_cell(
            "## Scoreboard\n\n"
            "Fault rules: hours summed over equipment. Metric / utility rules: **mean** for zone temperature and comfort %, "
            "**sum** for hour totals; see per-equipment tables on each rule."
        ),
        new_code_cell(f"nb.scoreboard({ids!r}, data)"),
        new_markdown_cell("## DataFusion coverage\n\nRules executed on DataFusion and whose fault hours match DuckDB (requires ``open-fdd[datafusion]``)."),
        new_code_cell("nb.datafusion_coverage(data)"),
        new_markdown_cell("## How to read a rule\n\n" + HOW_TO_READ),
        new_markdown_cell("## Rules"),
    ]
    shared_pandas: set[str] = set()
    for r in rules:
        if r.id in TEXTBOOK_FAULT_RULES:
            cells.append(new_markdown_cell(head_md(r)))
            cells.append(new_code_cell(
                f'r = nb.rule("{r.id}")\n'
                "from IPython.display import display, HTML\n"
                "display(r.math)\n"
                "r.side_by_side()      # short authored SQL + inline pandas twin\n"
                "res = r.compare(data)      # DuckDB + pandas (+ DataFusion when installed)\n"
                "display(res)\n"
                "res.plot()      # signals and fault lanes (saved as image/png when executed)\n"
                f"{_FAULT_EXPANDED_APPENDIX}"
            ))
        else:
            cells.extend(rule_section_cells(r, shared_pandas))
    cells.extend(appendix_cells(ids, shared_pandas))
    return new_notebook(cells=cells, metadata=_meta())


def analytics_notebook():
    from open_fdd import notebook as nb
    from open_fdd.notebook.analytics import validate_analytics_notebook_inline_sources
    from open_fdd.notebook import source_blocks as sb

    validate_analytics_notebook_inline_sources()
    names = nb.analytics_names()
    toc = " · ".join(f"[{n}](#{anchor(n)})" for n in names)
    cells = [
        new_markdown_cell(
            "# Analytics queries: SQL, DataFusion, and pandas\n\n"
            f"{notebook_nav(analytics=True)}\n\n"
            "The analytics behind the NF app's charts (box plots, zone band, economizer, motor run hours, ...) are SQL queries, each with a pandas "
            f"twin in `open_fdd.analytics`. Nightly CI (`open_fdd.parity.analytics_leg`) proves DuckDB SQL and pandas match (PostgreSQL when configured). "
            f"This notebook compares DuckDB SQL, pandas, and DataFusion (when installed) on all {len(names)} queries.\n\n"
            "**How to read a query.** A short description, **SQL**, **DataFusion**, and **pandas**, then a verdict badge with the comparison note and one figure or "
            "table: SQL is red, pandas is blue (dotted line or x), so a match shows the two drawn on top of each other. All times are UTC. "
            "Units are SI (degC, K for differences, percent, hours); legacy API names ending in `_f` carry SI values. "
            "Compare: the same rows by key and the same values within the tolerance of the parity tests." + stamp_line() +
            f"\n\n## Contents\n\n[Setup](#setup) · [Stress verdict](#stress-verdict) · [Scoreboard](#scoreboard) · {toc}"
        ),
        new_markdown_cell(install_note()),
        new_code_cell(install_cell()),
        new_markdown_cell("## Setup\n\n`nb.dataset` generates deterministic synthetic SI data; the queries read it as the NF app's core tables "
                          "(`fdd.point`, `fdd.input_sample`) on in-process DuckDB."),
        new_code_cell(
            f"from IPython.display import display, HTML\n"
            f"from open_fdd import notebook as nb\n%matplotlib inline\n\n"
            f"data = nb.dataset(equips={EQUIPS}, days={DAYS}, seed={SEED}, profile={PROFILE!r})   # inject: every rule fires for plots\ndata"
        ),
        new_markdown_cell("## Stress verdict\n\nThe nightly analytics leg (`open_fdd.parity.analytics_leg`) repeats every query on the generated parity dataset at 4 and 8 "
                          "equipment, 3 and 7 days, on DuckDB and PostgreSQL. Here the same leg runs at a small size on DuckDB: a verdict and the SQL time per query."),
        new_code_cell("rep = nb.analytics_stress(equips=2, days=2)"),
        new_markdown_cell("## Scoreboard\n\nOne row per query: rows returned by each side and the verdict."),
        new_code_cell("nb.analytics_scoreboard(data=data)"),
        new_markdown_cell("## Queries"),
    ]
    _PANDAS_INLINE_MAX = 55
    from open_fdd.notebook.analytics import ANALYTICS_NOTEBOOK_INLINE, analytics_notebook_pandas_markdown

    def _pandas_section(name: str, q) -> tuple[list, str]:
        if name in ANALYTICS_NOTEBOOK_INLINE:
            py = sb.sanitize_shown_source(analytics_notebook_pandas_markdown(name))
            return [new_markdown_cell("#### pandas\n\n" + fenced("python", py))], ""
        py = sb.sanitize_shown_source(str(q.pandas_source))
        lines = py.count("\n") + 1 if py.strip() else 0
        appendix = ""
        if lines > _PANDAS_INLINE_MAX:
            appendix = f'nb.show_pandas_twin_appendix("{name}")\n'
        return [new_markdown_cell("#### pandas\n\n" + fenced("python", py))], appendix

    for name in names:
        q = nb.analytics(name)
        cells.append(new_markdown_cell(f"### {name}\n\n{q.description}."))
        cells.append(new_markdown_cell(sb.analytics_sql_section_markdown(name)))
        cells.append(new_markdown_cell(sb.analytics_datafusion_section_markdown(name)))
        py_cells, py_appendix = _pandas_section(name, q)
        cells.extend(py_cells)
        cells.append(new_code_cell(f'q = nb.analytics("{name}")\nres = q.compare(data)      # DuckDB SQL, pandas, and DataFusion when installed\nres'))
        plot_cell = "res.plot()\n" + _analytics_expanded_appendix(name) + py_appendix
        cells.append(new_code_cell(plot_cell))
    from open_fdd.notebook.analytics import analytics_notebook_pandas_appendices

    appendices = analytics_notebook_pandas_appendices()
    if appendices:
        links = " · ".join(f"[{title}](#{anchor(title)})" for title, _ in appendices)
        cells.append(new_markdown_cell(f"## Shared pandas appendices\n\nFull function twins referenced above. {links}"))
        for title, src in appendices:
            cells.append(new_markdown_cell(f"### {title}\n\n" + fenced("python", sb.sanitize_shown_source(src))))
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


def notebook_cell_sources(nb) -> str:
    """Normalized markdown+code sources for drift checks (outputs and execution counts ignored)."""
    parts = []
    for cell in nb.cells:
        if cell.cell_type in ("markdown", "code"):
            parts.append(cell.source.replace("\r\n", "\n").rstrip())
    return "\n\n---\n\n".join(parts) + "\n"


_GH_OPENFDD_REF = re.compile(r"https://github\.com/bbartling/open-fdd/(?:blob|tree)/([^/\s#\)\"']+)", re.I)
_LEGACY_FORBIDDEN = re.compile(r"blob/notebooks|github\.com/[^/]+/[^/]+/pull/|github\.com/[^/]+/[^/]+/commit/", re.I)


def find_forbidden_links(text: str) -> list[str]:
    """PR/commit/notebooks-branch links and any github.com/bbartling/open-fdd URL not on ``master``."""
    hits: list[str] = []
    if _LEGACY_FORBIDDEN.search(text):
        hits.extend(_LEGACY_FORBIDDEN.findall(text))
    for m in _GH_OPENFDD_REF.finditer(text):
        if m.group(1).lower() != "master":
            hits.append(m.group(0))
    return hits


def execute(nb, timeout: int, cwd: Path):
    """Run the cells in a kernel (install cell is the committed capability check; wheel installed before execute)."""
    from nbconvert.preprocessors import ExecutePreprocessor

    ExecutePreprocessor(timeout=timeout, kernel_name="python3", allow_errors=False).preprocess(nb, {"metadata": {"path": str(cwd)}})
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
        rows.append(f"| [{title}]({fname(slug)}) | {len(fam[slug])} | {counts} | {blurb} |")
    rows.append(f"| [Analytics queries]({ANALYTICS_FILE}) | {n_analytics} | each query shows its own verdict | "
                "The SQL analytics of the charts (box plots, zone band, economizer, run hours, anomaly screen) against their pandas twins. |")
    rows.append(
        "| [RDF to fault detection](rdf_to_fault_detection.ipynb) | FC1 | hand-authored | "
        "223P RDF → SHACL → bindings → measurements → SQL / pandas / DataFusion (5.2.0 flagship; not generated here). |"
    )
    tot = Counter(verdicts.values()) if verdicts else Counter()
    totals = (f"All {sum(tot.values())} fault rules: " + " · ".join(f"{label(v)} {tot[v]}" for v in VERDICTS if tot[v]) + ".\n\n") if verdicts else ""
    pin = _pypi_pin()
    text = (
        "# Open-FDD parity notebooks\n\n"
        "The SQL rule pack, DataFusion parity SQL, and the pandas rules are shown side by side on the same synthetic SI data. "
        "One notebook per rule family, plus one for analytics. Each rule shows what the fault means, its equation, authored SQL, "
        "DataFusion-prepared SQL, inlined pandas, and a plot of the DuckDB SQL vs pandas verdict.\n\n"
        f"Install **open-fdd {pin}** from a matching checkout (`pip install -e \".[notebook,datafusion]\"`) or local wheel, then run the "
        "capability check cell in each notebook. PyPI pin returns when a compatible wheel ships.\n\n"
        "| Notebook | Rules | Verdicts | What it covers |\n|---|---|---|---|\n" + "\n".join(rows) + "\n\n" + totals +
        "`Match`: fault hours agree within 1e-6 h. `Known difference`: listed with a reason in `open_fdd/data/parity_known_differences.json`. `Mismatch`: a bug. "
        "`SQL only`: no pandas twin. `No fault`: both agree and nothing fired on the test data.\n\n"
        "Regenerate (per release): `python scripts/gen_parity_notebooks.py --out examples/notebooks --jobs 3`. "
        "RDF flagship (hand-authored; not generated here): "
        "`pip install -e \".[notebook,ontology-align,datafusion,duckdb]\"` plus `nbformat`, `nbconvert`, and "
        "`ipykernel`, then `python scripts/build_rdf_education_notebook.py --execute`. "
        "CI runs `tests/test_notebooks.py` on every PR that touches the generator or committed notebooks." + stamp_line() + "\n"
    )
    (out / "README.md").write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "examples" / "notebooks"), help="output directory (default examples/notebooks)")
    ap.add_argument("--no-execute", action="store_true", help="write the cells only, without running them")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds allowed per cell")
    ap.add_argument("--only", default="all", help="one family slug (" + ", ".join(FAMILIES) + "), `analytics`, or `all` (default)")
    ap.add_argument("--stamp", default="", help="package stamp shown in notebooks (default: open-fdd version from pyproject)")
    ap.add_argument("--jobs", type=int, default=1, help="notebooks executed in parallel")
    args = ap.parse_args()
    if args.only not in (*FAMILIES, "analytics", "all"):
        ap.error(f"--only: one of {', '.join(FAMILIES)}, analytics, all")
    global STAMP
    STAMP = args.stamp or default_stamp()
    os.environ["MPLBACKEND"] = "module://matplotlib_inline.backend_inline" if not args.no_execute else "Agg"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    builds = build_all(args.only)
    print(f"built {len(builds)} notebook(s) in {time.time() - t0:.1f} s", flush=True)

    verdicts = {}
    if not args.no_execute:
        import subprocess as sp

        sp.check_call([sys.executable, "-m", "pip", "install", "-q", "-e", f"{ROOT}[notebook,datafusion]"])
        if args.only == "all":
            from open_fdd import notebook as nb

            print("running every rule once for the index ...", flush=True)
            data = nb.dataset(equips=EQUIPS, days=DAYS, seed=SEED, profile=PROFILE)
            frame = nb.scoreboard_frame(None, data)
            verdicts = dict(zip(frame["Rule"], frame["Verdict"]))

    def finish(item):
        name, notebook = item
        t = time.time()
        sources = [c.source for c in notebook.cells]
        if not args.no_execute:
            execute(notebook, args.timeout, out)
            for cell, src in zip(notebook.cells, sources, strict=True):
                cell.source = src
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
