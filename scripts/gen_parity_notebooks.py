#!/usr/bin/env python3
"""Build the two parity notebooks (pandas vs SQL, with plots) and optionally execute them.

    python scripts/gen_parity_notebooks.py                      # build + execute into examples/notebooks (git-ignored)
    python scripts/gen_parity_notebooks.py --no-execute         # cells only, no outputs
    python scripts/gen_parity_notebooks.py --out /tmp/nb        # write somewhere else

The cells are generated from the code on this checkout, so the rule SQL and the pandas source shown in each section are
the code that runs. Needs the ``oracle`` and ``test`` extras (pandas, duckdb), matplotlib, nbformat, nbconvert and
ipykernel. Executed notebooks are published by ``.github/workflows/parity-notebooks.yml`` to the ``notebooks`` branch.
"""
from __future__ import annotations

import argparse
import importlib
import inspect
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NB_SRC = ROOT / "examples" / "notebooks"

import nbformat  # noqa: E402
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook  # noqa: E402

SEED, EQUIPS, DAYS = 0, 2, 7
EXAMPLE_RULE = "FC1"
BLOB = "https://github.com/bbartling/open-fdd/blob/master/"


def details(summary: str, lang: str, code: str, note: str = "") -> str:
    """A collapsed block. The blank lines after <summary> and before </details> are needed for GitHub to render the fence."""
    body = f"{note}\n\n" if note else ""
    return f"<details>\n<summary>{summary}</summary>\n\n{body}```{lang}\n{code.rstrip()}\n```\n\n</details>"


def rel(path: str) -> str:
    return Path(path).resolve().relative_to(ROOT).as_posix()


def pandas_source(rule_id: str):
    """(label, path, line, source) of the pandas twin's function of an SQL rule id, or None."""
    from open_fdd.parity.pandas_ref import PANDAS_ID
    from open_fdd.rules import RULES_BY_ID

    rule = RULES_BY_ID.get(PANDAS_ID.get(rule_id, rule_id))
    if rule is None:
        return None
    fn = rule.compute
    lines, start = inspect.getsourcelines(fn)
    return rule.id, rel(inspect.getsourcefile(fn)), start, "".join(lines)


def rule_cells(rid, pack, catalog, missing, section):
    """Parts of the rule text and the collapsed sources. ``section`` True: a heading (the anchor is the lowercase id)."""
    cat = catalog.get(rid, {})
    r = pack["rules"][rid]
    parts = [f"### {rid}"] if section else []
    if cat.get("description"):
        parts.append(cat["description"])
    roles = list(cat.get("required_roles", [])) + [f"{x} (optional)" for x in cat.get("optional_roles", [])]
    if roles:
        parts.append("Input roles: " + ", ".join(f"`{x}`" for x in roles))
    parts.append(details(f"SQL ({rid}, pack-postgres.json)", "sql", r["sql"]))
    if r.get("timeline_sql"):
        parts.append(details(f"SQL fault lane ({rid} timeline_sql)", "sql", r["timeline_sql"]))
    else:
        parts.append(f"_No `timeline_sql`: {r.get('timeline_reason') or 'no per-sample SQL view'}._")
    src = pandas_source(rid)
    if src:
        pid, path, line, code = src
        parts.append(details(f"pandas ({pid}: {path}:{line})", "python", code))
    else:
        missing.append(rid)
        parts.append("_No pandas twin: this rule is SQL only (see `open_fdd.parity.pandas_ref.twin_rule_ids`)._")
    return parts


def anchor(rid: str) -> str:
    """GitHub heading slug: lowercase, spaces to hyphens, punctuation other than hyphen and underscore dropped."""
    slug = re.sub(r"[^\w\- ]", "", rid.lower()).replace(" ", "-")
    if slug != rid.lower():
        raise SystemExit(f"rule id {rid!r} does not give a plain heading anchor ({slug!r})")
    return slug


def fault_notebook():
    sys.path.insert(0, str(NB_SRC))
    import nbhelpers as nbh   # the helpers the notebook imports; used here only to split the rules into sections

    pack = json.loads((ROOT / "sql/fdd/generated/pack-postgres.json").read_text(encoding="utf-8"))
    catalog = {r["id"]: r for r in json.loads((ROOT / "sql/fdd/generated/fdd-catalog.json").read_text(encoding="utf-8"))["rules"]}
    rule_ids = sorted(pack["rules"])
    print("fault notebook: running every rule once to decide which rules fire ...", flush=True)
    nbh.setup(seed=SEED, equips=EQUIPS, days=DAYS)
    firing = [r for r in rule_ids if nbh.fires(r)]
    quiet = [r for r in rule_ids if not nbh.fires(r)]
    by_verdict: dict[str, list[str]] = {}
    for r in firing:
        by_verdict.setdefault(nbh.verdict(r), []).append(r)
    toc = [f"**{v.title()}** ({len(ids)}): " + " · ".join(f"[{r}](#{anchor(r)})" for r in ids)
           for v, ids in sorted(by_verdict.items(), key=lambda kv: kv[0] != "MISMATCH")]
    toc.append(f"**No fault, or SQL only** ({len(quiet)}): [one table at the end](#rules-with-no-fault-on-this-dataset)")
    intro = (
        "# Fault rules: SQL vs pandas on the same data\n\n"
        "**Abstract.** Every fault rule of Open-FDD exists twice: as portable SQL (the rule pack that DuckDB or Timescale runs inside the Normal "
        "Framework app) and as a pandas function (the Python package). This notebook runs both on the same synthetic building data, scores "
        f"all {len(rule_ids)} rules, and shows for each rule that fires the input signals, the fault episodes each engine found, and "
        "the rule's tunable parameters. Fault time is written as `18 h 05 min`; every time is UTC.\n\n"
        "| Dataset card | |\n|---|---|\n"
        f"| Generator | `open_fdd.parity.generate(seed={SEED}, equips={EQUIPS}, days={DAYS}, profile=\"basic\")`, deterministic |\n"
        f"| Equipment | {EQUIPS} air handlers; equipment 0 is mostly healthy, the others carry injected faults |\n"
        f"| Span and step | {DAYS} days, 5-minute samples |\n"
        "| Units | SI only: degC, Pa, L/s, percent, 0/1 (imperial is display-only in the app) |\n"
        "| SQL side | `sql/fdd/generated/pack-postgres.json` on Python DuckDB, the pack the NF app runs |\n"
        "| pandas side | rule functions of `open_fdd.rules` through `open_fdd.parity.pandas_ref` |\n"
        "| Verdict policy | `open_fdd.parity.compare`, the policy CI uses |\n\n"
        "**Verdicts.** `MATCH`: fault hours agree within 1e-6 h on every equipment. `KNOWN DIFFERENCE`: listed in "
        "`open_fdd/data/parity_known_differences.json` with a reason. `MISMATCH`: not listed (a bug). `SQL ONLY`: aggregate with no pandas twin. "
        "`NO FAULT`: both agree and nothing fired on this dataset.\n\n"
        "**How to read a rule section.**\n\n"
        "1. Verdict badge and, for a known difference, the reason.\n"
        "2. Fault time per equipment: pandas, SQL, difference and share of operating time (raw hours in the muted column).\n"
        "3. Episodes table for the plotted equipment: start, end and duration from each engine side by side. The main episode is the longest SQL one.\n"
        "4. A 7-day overview with the fault spans shaded, then a zoom on the main episode (2 h before to 2 h after; 6 to 24 h wide). The light red band "
        "marks the episode on every panel. Panels: the rule's input roles in SI, then the pandas fault lane (blue) and the SQL fault lane (red), 1 = fault.\n"
        "5. Rule tuner: the tunable parameters with SI defaults from `sql/fdd/tuning_catalog.json`. A dashed purple line on an input panel marks a "
        "default threshold, only where the catalog makes the link unambiguous.\n\n"
        "Rerun: `python scripts/gen_parity_notebooks.py` (see `examples/notebooks/README.md`). This file is generated; do not edit it by hand.")
    cells = [
        new_markdown_cell(intro),
        new_code_cell("import sys\nsys.path.insert(0, \".\")      # examples/notebooks: the plotting helpers\nimport nbhelpers as nb\n\n"
                      f"ds = nb.setup(seed={SEED}, equips={EQUIPS}, days={DAYS})   # generate, load DuckDB, run all SQL rules and pandas twins, set the figure style\n"
                      "print(ds.key(), \"|\", len(ds.history), \"history rows |\", [e[\"equipment_id\"] for e in ds.equipment])"),
        new_markdown_cell("## Scoreboard\n\nOne row per rule. Times are summed over the equipment; the difference is pandas minus SQL."),
        new_code_cell("nb.scoreboard()"),
        new_markdown_cell("## Contents\n\n" + "\n\n".join(toc)),
        new_markdown_cell(
            f"## How the SQL is called\n\nEach rule in the pack is one SQL text (`pack[\"rules\"][rule_id][\"sql\"]`) that returns fault hours per equipment "
            f"from the `history` table. Rules with a per-sample view also have a `timeline_sql` that returns the 0/1 fault lane used in the figures. "
            f"Example: **{EXAMPLE_RULE}**.\n\n"
            + details(f"SQL of {EXAMPLE_RULE} (pack-postgres.json)", "sql", pack["rules"][EXAMPLE_RULE]["sql"])),
        new_code_cell(f"sql = nb.C.pack[\"rules\"][\"{EXAMPLE_RULE}\"][\"sql\"]\nnb.C.conn.execute(sql).df()      # one row per equipment: fault hours"),
        new_markdown_cell("## How the pandas twin is called\n\nThe pandas side builds one frame per equipment (columns are Haystack-style role names) and "
                          "calls the rule through `pandas_rule_result`, which returns the fault hours, a status and the per-sample mask."),
        new_code_cell("from open_fdd.parity.pandas_ref import pandas_rule_result\n\n"
                      "frame = nb.C.frames[\"AHU-2\"].copy()\n"
                      f"hours, status, result = pandas_rule_result(\"{EXAMPLE_RULE}\", frame, nb.C.weather, poll_seconds=300.0)\n"
                      "print(nb.fmt_duration(hours), status)\nresult.confirmed_fault.astype(int).groupby(result.confirmed_fault.index.date).sum()   # fault samples per day"),
        new_markdown_cell(f"## The rules that fire ({len(firing)})\n\nEach section: what the rule says, the SQL and the pandas code that ran (collapsed), then the result."),
    ]
    missing = []
    for rid in firing:
        cells.append(new_markdown_cell("\n\n".join(rule_cells(rid, pack, catalog, missing, True))))
        cells.append(new_code_cell(f"nb.show_rule(\"{rid}\")"))
    cells.append(new_markdown_cell(
        f"## Rules with no fault on this dataset\n\n{len(quiet)} rules did not fire here, or are SQL-only aggregates. Not firing on this data is not "
        "evidence that a rule works: the parity tests in CI also run stress datasets that trigger them. The code of each rule is below the table."))
    cells.append(new_code_cell("nb.nofault_table(" + repr(quiet) + ")"))
    for rid in quiet:
        body = "\n\n".join(rule_cells(rid, pack, catalog, missing, False))
        cells.append(new_markdown_cell(f"<details>\n<summary><b>{rid}</b>: {catalog.get(rid, {}).get('description', '')}</summary>\n\n{body}\n\n</details>"))
    return new_notebook(cells=cells, metadata=_meta()), missing


def analytics_notebook():
    cov = json.loads((ROOT / "tests/parity/coverage.json").read_text(encoding="utf-8"))["analytics"]
    names = sorted(cov)
    toc = " \u00b7 ".join(f"[{n}](#{anchor(n)})" for n in names)
    cells = [
        new_markdown_cell(
            "# Analytics queries: SQL vs pandas on the same data\n\n"
            "**Abstract.** The analytics behind the NF app's charts (box plots, zone band, economizer, motor run hours, ...) are SQL files in "
            "`sql/analytics/`, each with a pandas twin in `open_fdd/analytics/`. CI proves that both return the same answer. This notebook runs both on "
            f"the same deterministic synthetic data for all {len(names)} queries, scores them, and shows the SQL output next to the pandas output.\n\n"
            "| Dataset card | |\n|---|---|\n"
            "| Data | the builders of the CI tests (`tests/test_sql_*.py`), deterministic, loaded by path |\n"
            "| Units | SI: degC, K for differences, percent, hours. Legacy API names ending in `_f` carry SI values |\n"
            "| SQL side | the `sql/analytics/*.sql` text, rendered by `open_fdd/analytics/sql_*.py`, run on in-process DuckDB or SQLite |\n"
            "| pandas side | the twin function named in `tests/parity/coverage.json` |\n"
            "| Compare | same rows by key, same values within 1e-6 (relative and absolute) |\n\n"
            "**How to read a query section.** A verdict badge with the comparison note, then one figure or table: SQL is red, pandas is blue "
            "(dotted line or x), so a match shows the two drawn on top of each other. Source blocks are collapsed. All times are UTC.\n\n"
            "Rerun: `python scripts/gen_parity_notebooks.py`. This file is generated; do not edit it by hand."),
        new_code_cell("import sys\nsys.path.insert(0, \".\")      # examples/notebooks: the helpers\nimport analytics_helpers as ah\nah.setup()     # figure style shared with the fault notebook\nresults = {}"),
        new_markdown_cell("## Scoreboard\n\nOne row per query: rows returned by each side and the verdict."),
        new_code_cell("import json\ncoverage = json.load(open(\"../../tests/parity/coverage.json\"))[\"analytics\"]\nah.scoreboard(sorted(coverage), coverage)"),
        new_markdown_cell("## Contents\n\n" + toc),
        new_markdown_cell(f"## The {len(names)} queries"),
    ]
    missing = []
    for name in names:
        c = cov[name]
        parts = [f"### {name}", f"Test that runs it in CI: `{c['test']}`."]
        sql_path = ROOT / "sql" / "analytics" / f"{name}.sql"
        parts.append(details(f"SQL (sql/analytics/{name}.sql)", "sql", sql_path.read_text(encoding="utf-8"),
                             "A template: the `{...}` placeholders are filled by the `render_*` function in `open_fdd/analytics/sql_*.py` "
                             "(site, points, window), which is what runs."))
        mod, fn = c["pandas"].split(":")
        try:
            obj = getattr(importlib.import_module(mod), fn)
            lines, start = inspect.getsourcelines(obj)
            parts.append(details(f"pandas ({mod}.{fn}: {rel(inspect.getsourcefile(obj))}:{start})", "python", "".join(lines)))
        except Exception as exc:  # noqa: BLE001
            missing.append(f"{name}: {exc}")
            parts.append(f"_pandas twin `{c['pandas']}` could not be resolved ({exc})._")
        cells.append(new_markdown_cell("\n\n".join(parts)))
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(NB_SRC), help="output directory (default examples/notebooks)")
    ap.add_argument("--no-execute", action="store_true", help="write the cells only, without running them")
    ap.add_argument("--timeout", type=int, default=3600, help="seconds allowed per cell")
    ap.add_argument("--only", choices=["fault", "analytics"], help="build one notebook")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    builds = {"fault_rules_sql_vs_pandas.ipynb": fault_notebook, "analytics_sql_vs_pandas.ipynb": analytics_notebook}
    for fname, build in builds.items():
        if args.only and not fname.startswith(args.only):
            continue
        t0 = time.time()
        nb, missing = build()
        if missing:
            print(f"{fname}: no pandas source for {len(missing)}: {missing}")
        if not args.no_execute:
            execute(nb, args.timeout)
        nbformat.validate(nb)
        nbformat.write(nb, out / fname)
        size = (out / fname).stat().st_size / 1e6
        print(f"{fname}: {len(nb.cells)} cells, {size:.2f} MB, {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
