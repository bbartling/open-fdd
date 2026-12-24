#!/usr/bin/env python3
"""Build individual engineering notebooks (114 computations).

    python scripts/gen_engineering_notebooks.py --pilot --out examples/notebooks --jobs 3
    python scripts/gen_engineering_notebooks.py --id ECON-1 --out examples/notebooks
    python scripts/gen_engineering_notebooks.py --faults --no-execute
    python scripts/gen_engineering_notebooks.py --all --no-execute
    python scripts/gen_engineering_notebooks.py --all --keep-outputs     # new text, recorded tables and figures kept
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import nbformat  # noqa: E402
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook  # noqa: E402

SEED, EQUIPS, DAYS, PROFILE = 0, 4, 7, "inject"
STAMP = ""

_GH_OPENFDD_REF = re.compile(r"https://github\.com/bbartling/open-fdd/(?:blob|tree)/([^/\s#\)\"']+)", re.I)
_LEGACY_FORBIDDEN = re.compile(r"blob/notebooks|github\.com/[^/]+/[^/]+/pull/|github\.com/[^/]+/[^/]+/commit/", re.I)


def _pypi_pin() -> str:
    from open_fdd.version import package_version

    return package_version()


def install_note() -> str:
    pin = _pypi_pin()
    return (
        f"From the repo root: `pip install -e \".[notebook,datafusion]\"` (open-fdd **{pin}**). "
        "The check cell below validates the runtime."
    )


def install_cell() -> str:
    return "from open_fdd.notebook.bootstrap import ensure_notebook_runtime\nensure_notebook_runtime()\n"


def default_stamp() -> str:
    from open_fdd.version import app_version, package_version

    app = app_version()
    return f"open-fdd {package_version()}" + (f" · rules {app}" if app else "")


def stamp_line() -> str:
    return f"\n\n<sub>{STAMP}</sub>" if STAMP else ""


def _meta() -> dict:
    return {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python"}}


def fenced(lang: str, body: str) -> str:
    return f"```{lang}\n{body.rstrip()}\n```"


def find_forbidden_links(text: str) -> list[str]:
    hits: list[str] = []
    if _LEGACY_FORBIDDEN.search(text):
        hits.extend(_LEGACY_FORBIDDEN.findall(text))
    for m in _GH_OPENFDD_REF.finditer(text):
        if m.group(1).lower() != "master":
            hits.append(m.group(0))
    return hits


def notebook_cell_sources(nb) -> str:
    parts = []
    for cell in nb.cells:
        if cell.cell_type in ("markdown", "code"):
            parts.append(cell.source.replace("\r\n", "\n").rstrip())
    return "\n\n---\n\n".join(parts) + "\n"


def execute(nb, timeout: int, cwd: Path):
    from nbconvert.preprocessors import ExecutePreprocessor

    ExecutePreprocessor(timeout=timeout, kernel_name="python3", allow_errors=False).preprocess(nb, {"metadata": {"path": str(cwd)}})


def keep_outputs(nbdoc, path: Path) -> None:
    """Carry the recorded outputs and cell ids over. Refuses when a code cell changed: its output would not belong to it."""
    old = nbformat.read(path, as_version=4)
    code, was = ([c for c in n.cells if c.cell_type == "code"] for n in (nbdoc, old))
    if [c.source.strip() for c in code] != [c.source.strip() for c in was]:
        raise SystemExit(f"{path}: a code cell changed, run it without --keep-outputs")
    for new, rec in zip(code, was, strict=True):
        new.outputs, new.execution_count, new.metadata = rec.outputs, rec.execution_count, rec.metadata
    if [c.cell_type for c in nbdoc.cells] == [c.cell_type for c in old.cells]:
        for new, rec in zip(nbdoc.cells, old.cells, strict=True):
            new.id = rec.id
    nbdoc.metadata = old.metadata


def fault_notebook(rule_id: str) -> nbformat.NotebookNode:
    from open_fdd import notebook as nb
    from open_fdd.notebook import engineering_display as ed

    r = nb.rule(rule_id)
    title = f"{rule_id} · {r.title}"
    cells = [
        new_markdown_cell(f"# {title}\n\n{r.why}{stamp_line()}"),
        new_markdown_cell("## Equation and limits\n\n" + r.math.markdown()),
        new_markdown_cell("## Required inputs\n\n" + ed.reader_inputs_table_markdown(rule_id)),
        new_markdown_cell("## Setup\n\n" + install_note()),
        new_code_cell(install_cell()),
        new_code_cell(
            "from open_fdd import notebook as nb\nfrom IPython.display import display\n"
            f"%matplotlib inline\n"
            f"data = nb.dataset(equips={EQUIPS}, days={DAYS}, seed={SEED}, profile={PROFILE!r})\n"
            f'r = nb.rule("{rule_id}")\n'
        ),
        new_markdown_cell("## SQL algorithm\n\n" + fenced("sql", ed.reader_fault_sql(rule_id)) + "\n\n" + ed.engines_markdown("rule", rule_id) + "\n\n" + ed.expanded_sql_help_markdown("rule", rule_id)),
        new_markdown_cell("## pandas algorithm\n\n" + fenced("python", ed.reader_fault_pandas(rule_id))),
        new_markdown_cell(
            "## Three-engine compare\n\n"
            "`r.compare(data)` runs DuckDB pack SQL, the pandas twin, and DataFusion (when `open-fdd[datafusion]` is installed)."
        ),
        new_code_cell(
            "res = r.compare(data)\n"
            "assert res.verdict in ('MATCH', 'NO FAULT'), res.verdict\n"
        ),
        new_markdown_cell("## Three-engine results\n\nVerdict table from `compare` (tolerances match CI parity tests)."),
        new_code_cell("display(res.table())"),
        new_markdown_cell("## Figures\n\nOverview and zoom on the equipment with most fault time (colorblind-friendly engine lanes)."),
        new_code_cell("res.plot()"),
        new_markdown_cell(
            "**Interpretation.** Synthetic inject data exercises every engine lane; see the verdict table above. "
            "[notebook catalog](../../README.md) · [rule docs](https://bbartling.github.io/open-fdd/rules/)."
        ),
    ]
    return new_notebook(cells=cells, metadata=_meta())


def analytics_notebook(name: str) -> nbformat.NotebookNode:
    from open_fdd import notebook as nb
    from open_fdd.notebook import engineering_display as ed

    q = nb.analytics(name)
    cells = [
        new_markdown_cell(f"# {name}\n\n{q.description}.{stamp_line()}"),
        new_markdown_cell("## Metric definition\n\n" + q.description + " All values are SI."),
        new_markdown_cell("## Inputs\n\n" + ed.reader_inputs_analytics_markdown(name)),
        new_markdown_cell("## Setup\n\n" + install_note()),
        new_code_cell(install_cell()),
        new_code_cell(
            "from open_fdd import notebook as nb\nfrom IPython.display import display\n"
            f"%matplotlib inline\n"
            f"data = nb.dataset(equips={EQUIPS}, days={DAYS}, seed={SEED}, profile={PROFILE!r})\n"
            f'q = nb.analytics("{name}")\n'
        ),
        new_markdown_cell("## SQL algorithm\n\n" + fenced("sql", ed.reader_analytics_sql(name)) + "\n\n" + ed.engines_markdown("analytics", name) + "\n\n" + ed.expanded_sql_help_markdown("analytics", name)),
        new_markdown_cell("## pandas algorithm\n\n" + fenced("python", ed.reader_analytics_pandas(name))),
        new_markdown_cell(
            "## Three-engine compare\n\n"
            "`q.compare(data)` runs portable DuckDB SQL, the pandas twin, and DataFusion (when installed) on the same prepared frames."
        ),
        new_code_cell("res = q.compare(data)\n"),
        new_markdown_cell("## Three-engine results\n\nQuantitative parity keyed by equipment or point (tolerances match CI analytics leg)."),
        new_code_cell(
            "from open_fdd.notebook import datafusion as dfmod\n"
            "from open_fdd.notebook.engineering_display import (\n"
            "    engineering_analytics_parity_table, engineering_analytics_parity_verdict)\n"
            "from open_fdd.notebook import style as st_\n"
            "assert res.verdict == 'MATCH', res.verdict\n"
            "if not dfmod.available():\n"
            "    raise RuntimeError('DataFusion required for three-way notebook parity')\n"
            "tbl = engineering_analytics_parity_table(res)\n"
            "parity = engineering_analytics_parity_verdict(tbl)\n"
            "print('Three-way parity:', parity)\n"
            "assert parity == 'MATCH', parity\n"
            "display(st_.base_style(tbl).map(st_.verdict_css, subset=['verdict']))\n"
        ),
        new_markdown_cell("## Figures"),
        new_code_cell("res.plot()"),
    ]
    if name == "economizer_metrics":
        # the cell prints its own heading, so the notebook keeps the 15 cells of the others
        cells.append(
            new_code_cell(
                "from open_fdd.notebook.engineering_display import economizer_interpretation_markdown\n"
                "from IPython.display import Markdown, display\n"
                "display(Markdown(economizer_interpretation_markdown(res)))\n"
            )
        )
    else:
        cells.append(
            new_markdown_cell(
                "**Interpretation.** Analytics rows must match between DuckDB SQL, pandas, and DataFusion on this dataset. "
                "[notebook catalog](../../README.md) · "
                "[analytics SQL cookbook](https://bbartling.github.io/open-fdd/rules/sql-cookbook.html)."
            )
        )
    return new_notebook(cells=cells, metadata=_meta())


IRREGULAR_SAMPLING_NOTE = """## Why sample times matter

Building data is rarely on an even grid. Many points report only when the value changes, and gaps happen. Every rule
therefore counts **time**, not samples: a reading holds until the next one, and a gap longer than one hour counts for
nothing.

Below, a fault flag has five samples. Counting samples as if they were five minutes apart gives the wrong duration. So does
assuming the fault lasted through the long gap."""
IRREGULAR_SAMPLING_CODE = """import pandas as pd

times = pd.to_datetime(['10:00', '10:05', '10:20', '12:00', '12:05'], format='%H:%M')
fault = pd.Series([1, 1, 1, 1, 0], index=times)

minutes_to_next = fault.index.to_series().diff().shift(-1).dt.total_seconds() / 60
held = minutes_to_next.where(minutes_to_next <= 60, 0)  # a gap over one hour is unknown, not faulted

pd.Series({
    'samples x 5 min': fault.sum() * 5,
    'through the gap': (fault * minutes_to_next).sum(),
    'held time (what the rules use)': (fault * held).sum(),
}, name='fault minutes')"""


def getting_started_notebook() -> nbformat.NotebookNode:
    from open_fdd.notebook import engineering_inventory as ei

    links = "\n".join(f"- [{r}]({ei.fault_notebook_relpath(r)})" for r in ei.PILOT_FAULT_RULES)
    alinks = "\n".join(f"- [{n}]({ei.analytics_notebook_relpath(n)})" for n in ei.PILOT_ANALYTICS)
    cells = [
        new_markdown_cell(
            "# Open-FDD engineering notebooks\n\n"
            "Short, source-derived walkthroughs of one fault rule or analytic at a time. "
            "Install open-fdd with the notebook extra, run `nb.dataset`, then compare pandas, DuckDB SQL, and DataFusion."
            f"{stamp_line()}\n\n"
            "The [notebook catalog](README.md) lists all **92** fault rules and **22** analytics queries.\n\n"
            "## Featured examples\n\n"
            f"### Fault detection\n{links}\n\n### Analytics\n{alinks}"
        ),
        new_markdown_cell("## Quick setup\n\n" + install_note()),
        new_code_cell(install_cell() + "\nfrom open_fdd import notebook as nb\nprint('ready:', len(nb.rule_ids()), 'fault rules,', len(nb.analytics_names()), 'analytics')"),
        new_markdown_cell(IRREGULAR_SAMPLING_NOTE),
        new_code_cell(IRREGULAR_SAMPLING_CODE),
    ]
    return new_notebook(cells=cells, metadata=_meta())


def write_catalog(out: Path, *, built_paths: set[str]) -> None:
    from open_fdd.notebook import engineering_inventory as inv
    pilot_rows = []
    for rid in inv.PILOT_FAULT_RULES:
        rel = inv.fault_notebook_relpath(rid)
        pilot_rows.append(f"| {rid} | Fault | [{rel}]({rel}) | Pilot |")
    for name in inv.PILOT_ANALYTICS:
        rel = inv.analytics_notebook_relpath(name)
        pilot_rows.append(f"| {name} | Analytics | [{rel}]({rel}) | Pilot |")

    walkthrough = "rdf_to_fault_detection.ipynb"
    pilot_rows.append(f"| RDF to fault detection | Walkthrough | [{walkthrough}]({walkthrough}) | Pilot |")

    showcase = (
        "## Featured examples\n\n"
        "| ID | Kind | Notebook | Status |\n|---|---|---|---|\n" + "\n".join(pilot_rows) + "\n\n"
    )

    by_cat: dict[str, list[str]] = {}
    for c in inv.all_computations():
        key = f"{c.kind}/{c.category}"
        built = c.rel_path in built_paths or (out / c.rel_path).is_file()
        mark = "✓" if built else "planned"
        path_cell = f"[{c.rel_path}]({c.rel_path})" if built else f"`{c.rel_path}`"
        by_cat.setdefault(key, []).append(f"| `{c.computation_id}` | {path_cell} | {mark} |")

    sections = []
    for key in sorted(by_cat):
        rows = "\n".join(sorted(by_cat[key]))
        sections.append(f"### {key}\n\n| Computation | Path | Built |\n|---|---|---|\n{rows}\n")

    legacy = inv.legacy_family_notebook_paths()
    leg_rows = "\n".join(f"| `{old}` | Browse `{new}` |" for old, new in legacy.items())

    pin = _pypi_pin()
    text = (
        "# Open-FDD engineering notebook library\n\n"
        "One notebook per fault rule (92) and per analytics query (22). "
        "The old family files (`faults_*.ipynb`) are short pages that link here.\n\n"
        f"{showcase}"
        "## Regenerate\n\n"
        f"`python scripts/gen_engineering_notebooks.py --all --out examples/notebooks --jobs 3` "
        f"(114 notebooks + `getting_started.ipynb`). Pilot-only: `--pilot`.\n\n"
        f"Install: `pip install -e \".[notebook,datafusion]\"` (open-fdd **{pin}**).\n\n"
        "## Canonical inventory (114)\n\n" + "\n".join(sections) + "\n"
        "## Legacy parity notebook map\n\n| Legacy file | Engineering folder |\n|---|---|\n" + leg_rows + "\n"
    )
    (out / "README.md").write_text(text, encoding="utf-8")

    for key in sorted({f"fault_detection/{c.category}" for c in inv.all_computations() if c.kind == "fault"}):
        sub = out / key
        sub.mkdir(parents=True, exist_ok=True)
        readme = sub / "README.md"
        lines = [c for c in inv.all_computations() if c.kind == "fault" and c.rel_path.startswith(key + "/")]
        rows = "\n".join(f"- [`{c.computation_id}`]({Path(c.rel_path).name})" for c in sorted(lines, key=lambda x: x.computation_id))
        readme.write_text(f"# {key.split('/')[-1].replace('_', ' ').title()}\n\n{rows}\n", encoding="utf-8")

    for key in sorted({f"analytics/{c.category}" for c in inv.all_computations() if c.kind == "analytics"}):
        sub = out / key
        sub.mkdir(parents=True, exist_ok=True)
        lines = [c for c in inv.all_computations() if c.kind == "analytics" and c.rel_path.startswith(key + "/")]
        rows = "\n".join(f"- [`{c.computation_id}`]({Path(c.rel_path).name})" for c in sorted(lines, key=lambda x: x.computation_id))
        (sub / "README.md").write_text(f"# {key.split('/')[-1].replace('_', ' ').title()}\n\n{rows}\n", encoding="utf-8")


def write_family_navigation(out: Path) -> None:
    """The old family files stay as one-cell pages that link to the notebooks that replaced them."""
    from open_fdd.notebook import engineering_inventory as inv

    for name, folder in inv.legacy_family_notebook_paths().items():
        links = "\n".join(
            f"- [{c.computation_id}]({c.rel_path})"
            for c in sorted(inv.all_computations(), key=lambda c: c.rel_path)
            if c.rel_path.startswith(folder)
        )
        title = folder.strip("/").split("/")[-1].replace("_", " ").capitalize()
        nbdoc = nbformat.v4.new_notebook(
            cells=[
                nbformat.v4.new_markdown_cell(
                    f"# {title}\n\nEach computation now has its own notebook. Start with the [catalog](README.md), or open one below."
                    f"\n\n{links}",
                    id="navigation",
                )
            ],
            metadata={"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        )
        nbformat.validate(nbdoc)
        nbformat.write(nbdoc, out / name)


def select_builds(args) -> list[tuple[str, object]]:
    from open_fdd.notebook import engineering_inventory as inv

    problems = inv.inventory_problems()
    if problems:
        raise SystemExit("inventory check failed:\n  " + "\n  ".join(problems))

    builds: list[tuple[str, object]] = []
    if args.getting_started or args.pilot or args.all:
        builds.append(("getting_started.ipynb", getting_started_notebook()))

    comps = inv.all_computations()

    def want(c: inv.ComputationRef) -> bool:
        if args.id:
            return c.computation_id == args.id
        if args.pilot:
            return c.rel_path in inv.PILOT_NOTEBOOKS
        if args.faults and c.kind == "fault":
            return True
        if args.analytics and c.kind == "analytics":
            return True
        if args.all:
            return True
        return False

    for c in comps:
        if not want(c):
            continue
        if c.kind == "fault":
            builds.append((c.rel_path, fault_notebook(c.computation_id)))
        else:
            builds.append((c.rel_path, analytics_notebook(c.computation_id)))
    if not builds:
        raise SystemExit("nothing selected to build")
    return builds


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "examples" / "notebooks"))
    ap.add_argument("--no-execute", action="store_true")
    ap.add_argument("--keep-outputs", action="store_true",
                    help="run nothing: write the current text and keep the recorded output of every code cell that did not change")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--stamp", default="")
    ap.add_argument("--pilot", action="store_true", help="six pilot notebooks + getting_started + catalog")
    ap.add_argument("--all", action="store_true", help="all 114 notebooks")
    ap.add_argument("--faults", action="store_true")
    ap.add_argument("--analytics", action="store_true")
    ap.add_argument("--id", default="", help="one computation id (rule or analytic name)")
    ap.add_argument("--getting-started", action="store_true", dest="getting_started")
    ap.add_argument("--catalog-only", action="store_true", help="write README and category indexes only")
    args = ap.parse_args()
    if not any((args.pilot, args.all, args.faults, args.analytics, args.id, args.getting_started, args.catalog_only)):
        ap.error("pick --pilot, --id, --faults, --analytics, --all, or --catalog-only")

    global STAMP
    STAMP = args.stamp or default_stamp()
    os.environ["MPLBACKEND"] = "module://matplotlib_inline.backend_inline" if not args.no_execute else "Agg"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    if args.catalog_only:
        write_catalog(out, built_paths=set())
        write_family_navigation(out)
        print("catalog written")
        return 0

    builds = select_builds(args)
    built_paths: set[str] = set()

    if not (args.no_execute or args.keep_outputs):
        import subprocess as sp

        sp.check_call([sys.executable, "-m", "pip", "install", "-q", "-e", f"{ROOT}[notebook,datafusion]"])

    def finish(item):
        rel, nbdoc = item
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        sources = [c.source for c in nbdoc.cells]
        t0 = time.time()
        if args.keep_outputs:
            keep_outputs(nbdoc, path)
        elif not args.no_execute:
            execute(nbdoc, args.timeout, out)
            for cell, src in zip(nbdoc.cells, sources, strict=True):
                cell.source = src
        nbformat.validate(nbdoc)
        nbformat.write(nbdoc, path)
        built_paths.add(rel)
        print(f"{rel}: {len(nbdoc.cells)} cells, {path.stat().st_size / 1e6:.2f} MB, {time.time() - t0:.0f}s")

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(finish, builds))

    write_catalog(out, built_paths=built_paths)
    write_family_navigation(out)
    print("README.md and category indexes written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
