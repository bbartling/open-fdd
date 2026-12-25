"""Quality gates for the published notebooks: short, narrow, readable, executed and small enough for GitHub to render.

These read the committed ``.ipynb`` files, so they check what a visitor sees. ``OPENFDD_NOTEBOOK_DIR`` points them at another folder:
the Parity notebooks workflow uses it on the notebooks it has just executed.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest

from open_fdd.notebook import _data
from open_fdd.notebook import engineering_display as ed
from open_fdd.notebook import layout
from open_fdd.notebook.engineering_inventory import all_computations

nbformat = pytest.importorskip("nbformat")

ROOT = Path(__file__).resolve().parents[1]
FOLDER = Path(os.environ.get("OPENFDD_NOTEBOOK_DIR") or ROOT / "examples" / "notebooks")
RELS = sorted(c.rel_path for c in all_computations())
FAULT = ["Equation and limits", "Required inputs", "Setup", "SQL algorithm", "pandas algorithm", "Three-engine compare",
         "Three-engine results", "Figures"]
ANALYTICS = ["Metric definition", "Inputs", *FAULT[2:]]
MAX_BYTES = 1_000_000          # GitHub stops rendering large notebooks
MAX_CODE_LINES = 8             # a code cell calls the library; the algorithm is in the two fenced blocks
MAX_PROSE_WORDS = 350          # the longest text cell, code blocks aside


@pytest.fixture(scope="module")
def books():
    return {rel: nbformat.read(FOLDER / rel, as_version=4) for rel in RELS}


def _markdown(nb) -> list[str]:
    return [c.source for c in nb.cells if c.cell_type == "markdown"]


def _code(nb) -> list:
    return [c for c in nb.cells if c.cell_type == "code"]


def _block(nb, lang: str) -> list[str]:
    return re.findall(rf"```{lang}\n(.*?)\n```", "\n".join(_markdown(nb)), re.S)


def _is_fault(rel: str) -> bool:
    return rel.startswith("fault_detection/")


def test_every_notebook_tells_the_same_story_in_order(books):
    bad = {}
    for rel, nb in books.items():
        heads = re.findall(r"^## (.+)$", "\n".join(_markdown(nb)), re.M)
        if heads != (FAULT if _is_fault(rel) else ANALYTICS):
            bad[rel] = heads
    assert bad == {}


def test_each_algorithm_is_one_short_narrow_block(books):
    bad = {}
    for rel, nb in books.items():
        for lang in ("sql", "python"):
            blocks = _block(nb, lang)
            lines = blocks[0].splitlines() if blocks else []
            width = max(map(len, lines), default=0)
            if len(blocks) != 1 or not 3 <= len(lines) <= layout.MAX_LINES or width > layout.MAX_WIDTH:
                bad[f"{rel} {lang}"] = (len(blocks), len(lines), width)
    assert bad == {}


def test_the_opening_says_what_it_is_and_why(books):
    bad = {}
    for rel, nb in books.items():
        title, _, rest = _markdown(nb)[0].partition("\n")
        words = re.sub(r"<sub>.*?</sub>", "", rest).split()
        if not re.match(r"# \S", title) or len(words) < (12 if _is_fault(rel) else 4) or not words[-1].endswith("."):
            bad[rel] = (title, " ".join(words))
    assert bad == {}


def test_fault_notebooks_show_an_equation_with_every_default(books):
    bad = [rel for rel, nb in books.items() if _is_fault(rel) and not ("$$" in _markdown(nb)[1] and "where" in _markdown(nb)[1])]
    assert bad == []


def test_text_is_clean_and_not_a_wall(books):
    bad = {}
    for rel, nb in books.items():
        for text in _markdown(nb):
            prose = re.sub(r"```.*?```", "", text, flags=re.S)
            problems = re.findall(r"\bTODO\b|\bFIXME\b|\bTBD\b|\bNone\b|\{\{|\}\}|[ \t]{2,}(?=[a-z])|\.\.(?!/|\.)", prose) if "$$" not in prose else \
                re.findall(r"\bTODO\b|\bFIXME\b|\bTBD\b|\{\{", prose)
            if problems or len(prose.split()) > MAX_PROSE_WORDS or prose.count("$$") % 2 or text.count("```") % 2:
                bad[rel] = (problems, len(prose.split()))
    assert bad == {}


def test_code_cells_are_short_and_import_nothing_private(books):
    bad = {}
    for rel, nb in books.items():
        for cell in _code(nb):
            src = "\n".join(ln for ln in cell.source.splitlines() if not ln.startswith("%"))
            private = [n for x in ast.walk(ast.parse(src)) if isinstance(x, ast.ImportFrom) for n in [x.module or ""] if "._" in n]
            if len(src.splitlines()) > MAX_CODE_LINES or max(map(len, src.splitlines())) > layout.MAX_WIDTH or private:
                bad[rel] = src
    assert bad == {}


def test_notebooks_are_executed_top_to_bottom_without_noise(books):
    bad = {}
    for rel, nb in books.items():
        counts = [c.execution_count for c in _code(nb)]
        outputs = [o for c in _code(nb) for o in c.outputs]
        noise = [o.output_type for o in outputs if o.output_type == "error" or o.get("name") == "stderr"]
        if counts != list(range(1, len(counts) + 1)) or noise:
            bad[rel] = (counts, noise)
    assert bad == {}


def test_notebooks_stay_small_enough_to_render():
    assert {rel: n for rel in RELS if (n := (FOLDER / rel).stat().st_size) > MAX_BYTES} == {}


def test_every_result_shows_a_table_and_a_figure(books):
    bad = {}
    for rel, nb in books.items():
        data = [o.get("data", {}) for c in _code(nb) for o in c.outputs]
        tables, figures = sum("text/html" in d and "<table" in str(d["text/html"]) for d in data), sum("image/png" in d for d in data)
        if not (tables and figures):
            bad[rel] = (tables, figures)
    assert bad == {}


def test_every_ending_explains_the_result(books):
    """The last cell is about this notebook, not one sentence pasted under all of them."""
    bad = [rel for rel, nb in books.items() if not rel.endswith("economizer_metrics.ipynb") and "**How to read this.**" not in _markdown(nb)[-1]]
    assert bad == []


def test_the_suggested_setting_works():
    from open_fdd import notebook as nb
    from open_fdd.notebook.render import tunable

    missing = []
    for rule_id in _data.rule_ids():
        m = re.search(r'nb\.rule\("([^"]+)", tuning=(\{.*?\})\)', ed.fault_reading_markdown(rule_id))
        if not m:
            missing.append(rule_id)
            continue
        assert m[1] == rule_id
        nb.rule(rule_id, tuning=ast.literal_eval(m[2]))      # raises on an unknown key or a value out of range
    assert [r for r in missing if nb.rule(r).parameters and tunable(r)] == []


def test_folding_changes_the_layout_only():
    """Wide input, so every kind of break is used: strings, comments and brackets must survive."""
    py = ("raw = d['a'].notna() & d['b & c'].notna() & (d['a'] - eps_a > np.maximum(d['b & c'] + eps_b, d['d'] + eps_d)) "
          "| (d['e'] < f(d, 'x, y', 1.0)) & ~g(d)\n")
    out = layout.wrap_python(py)
    assert ast.dump(ast.parse(out)) == ast.dump(ast.parse(py))
    assert 1 < len(out.splitlines()) and max(map(len, out.splitlines())) <= layout.MAX_WIDTH
    sql = ("SELECT CASE WHEN a > 1.0 /* A AND B, C */ AND name IN ('x AND y','p,q') AND b_long_column_name > c_long_column_name + 2.5 "
           "/* D OR E */ THEN 1 ELSE 0 END AS f FROM t\n")
    out = layout.wrap_sql(sql)
    assert "".join(out.split()) == "".join(sql.split())
    assert "/* A AND B, C */" in out and "'x AND y'" in out and "/* D OR E */" in out
    assert max(map(len, out.splitlines())) <= layout.MAX_WIDTH


def test_a_big_comparison_lists_a_few_rows_and_checks_them_all(monkeypatch, capsys):
    import pandas as pd

    from open_fdd.notebook import datafusion as dfmod
    from open_fdd.notebook import style

    table = pd.DataFrame({"metric": "v", "verdict": ["MATCH"] * 500})
    shown = []
    monkeypatch.setattr(dfmod, "available", lambda: True)
    monkeypatch.setattr(ed, "engineering_analytics_parity_table", lambda res: table)
    monkeypatch.setattr(style, "ipython_display", lambda: type("D", (), {"display": staticmethod(shown.append)}))
    res = type("R", (), {"name": "x"})()
    ed.show_analytics_parity(res)
    assert len(shown[0].data) == ed.PARITY_ROWS_SHOWN and "500 values compared" in capsys.readouterr().out
    table.loc[499, "verdict"] = "MISMATCH"                  # far below the rows on show
    with pytest.raises(AssertionError, match="engines differ"):
        ed.show_analytics_parity(res)
