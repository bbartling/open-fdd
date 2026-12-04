#!/usr/bin/env python3
"""Build the two parity notebooks (pandas vs SQL, with plots) and optionally execute them.

    python scripts/gen_parity_notebooks.py                      # build + execute into examples/notebooks
    python scripts/gen_parity_notebooks.py --no-execute         # cells only (what is committed: no outputs)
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


def fault_notebook():
    pack = json.loads((ROOT / "sql/fdd/generated/pack-postgres.json").read_text(encoding="utf-8"))
    catalog = {r["id"]: r for r in json.loads((ROOT / "sql/fdd/generated/fdd-catalog.json").read_text(encoding="utf-8"))["rules"]}
    rule_ids = sorted(pack["rules"])
    cells = [
        new_markdown_cell(
            "# Fault rules: SQL vs pandas on the same data\n\n"
            "Every fault rule of Open-FDD exists twice: as portable SQL (the rule pack, run by DuckDB or Timescale in the NF app) and as a "
            "pandas function (the Python package). This notebook runs **both** on the **same synthetic building data** and shows, for each "
            "rule, the input signals, the pandas fault flag and the SQL fault flag, and whether they agree.\n\n"
            f"* **Data:** `open_fdd.parity.generate(seed={SEED}, equips={EQUIPS}, days={DAYS}, profile=\"basic\")`: {EQUIPS} equipment, {DAYS} days, "
            "5-minute samples, deterministic, everything in SI units (degC, Pa, L/s, percent, 0/1). Equipment 0 is mostly healthy; the others "
            "carry injected faults.\n"
            "* **SQL:** `sql/fdd/generated/pack-postgres.json`, run on Python DuckDB (the same pack the NF app runs).\n"
            "* **pandas:** the rule functions of `open_fdd.rules`, run through `open_fdd.parity.pandas_ref`.\n"
            "* **Verdict:** `open_fdd.parity.compare`, the policy CI uses. `MATCH`: fault hours agree within 1e-6 h on every equipment. "
            "`KNOWN DIFFERENCE`: listed in `open_fdd/data/parity_known_differences.json` with a reason. `MISMATCH`: not listed (a bug).\n"
            "* **Figures:** per rule, the equipment with the most fault hours, zoomed to 24 h around the first fault. Top: the rule's input "
            "roles with SI units. Then the pandas fault lane and the SQL fault lane (1 = fault).\n\n"
            "Rerun: `python scripts/gen_parity_notebooks.py` (see `examples/notebooks/README.md`). This file is generated; do not edit it by hand."),
        new_code_cell("import sys\nsys.path.insert(0, \".\")      # examples/notebooks: the plotting helper\nimport nbhelpers as nb\n\n"
                      f"ds = nb.setup(seed={SEED}, equips={EQUIPS}, days={DAYS})   # generate, load DuckDB, run all SQL rules and all pandas twins\n"
                      "print(ds.key(), \"|\", len(ds.history), \"history rows |\", [e[\"equipment_id\"] for e in ds.equipment])"),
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
                      "print(hours, status)\nresult.confirmed_fault.astype(int).groupby(result.confirmed_fault.index.date).sum()   # fault samples per day"),
        new_markdown_cell("## Summary\n\nOne verdict per rule. Rules without a pandas twin are SQL-only (aggregates, not faults)."),
        new_code_cell("import collections\nstatuses = nb.all_statuses(sorted(nb.C.pack[\"rules\"]))\n"
                      "print(nb.C.verdict.summary())\nprint(dict(collections.Counter(statuses.values())))\n"
                      "import pandas as pd\n"
                      "pd.DataFrame({\"rule\": list(statuses), \"verdict\": list(statuses.values())}).query(\"verdict != 'MATCH'\").reset_index(drop=True)"),
        new_markdown_cell(f"## The {len(rule_ids)} rules\n\nEach section: what the rule says, the SQL and the pandas code that ran (collapsed), then the result."),
    ]
    missing = []
    for rid in rule_ids:
        cat = catalog.get(rid, {})
        r = pack["rules"][rid]
        parts = [f"### {rid}"]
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
        cells.append(new_markdown_cell("\n\n".join(parts)))
        cells.append(new_code_cell(f"nb.show_rule(\"{rid}\")"))
    return new_notebook(cells=cells, metadata=_meta()), missing


def analytics_notebook():
    cov = json.loads((ROOT / "tests/parity/coverage.json").read_text(encoding="utf-8"))["analytics"]
    names = sorted(cov)
    cells = [
        new_markdown_cell(
            "# Analytics queries: SQL vs pandas on the same data\n\n"
            "The analytics behind the NF app's charts (box plots, zone band, economizer, motor run hours, ...) are SQL files in `sql/analytics/`, "
            "each with a pandas twin in `open_fdd/analytics/`. CI proves that both return the same answer. This notebook runs both on the "
            "**same deterministic synthetic SI data** (the builders the CI tests use, `tests/test_sql_*.py`) and shows, per query, the SQL output "
            "next to the pandas output with a MATCH line.\n\n"
            "* **SQL:** the `sql/analytics/*.sql` text, rendered by `open_fdd/analytics/sql_*.py` and run on in-process DuckDB or SQLite.\n"
            "* **pandas:** the twin function named in `tests/parity/coverage.json`.\n"
            "* **Compare:** same rows by key, same values within 1e-6 (relative and absolute). Red/filled = SQL; black dotted or x = pandas.\n"
            "* Units are SI (degC, K for differences, percent, hours). Legacy API names ending in `_f` carry SI values.\n\n"
            "Rerun: `python scripts/gen_parity_notebooks.py`. This file is generated; do not edit it by hand."),
        new_code_cell("import sys\nsys.path.insert(0, \".\")      # examples/notebooks: the helpers\nimport analytics_helpers as ah\nresults = {}"),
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
