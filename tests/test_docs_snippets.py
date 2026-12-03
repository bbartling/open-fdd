"""Run the Python snippets of the borrowing docs, so a doc that drifts from the code fails here.

The analytics quick start runs on in-memory SQLite and must print the numbers its comments claim. The SQL-rules
snippets replay the seeded parity dataset on in-memory DuckDB (no network); skipped when DuckDB is missing. They are
checked for running and returning rows (the Parquet one asserts FC1 parity itself), not against their comments. The
SQL test takes about 3 minutes (dataset generation).
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _blocks(name: str) -> list[str]:
    text = (ROOT / "docs" / "rules" / name).read_text(encoding="utf-8")
    return re.findall(r"```python\n(.*?)```", text, flags=re.S)


def _utf8_open(file, mode="r", *args, **kwargs):
    """The docs assume a UTF-8 locale; make ``open`` text mode UTF-8 so the snippets also run on Windows."""
    if "b" not in mode and "encoding" not in kwargs and not args[1:2]:
        kwargs["encoding"] = "utf-8"
    return open(file, mode, *args, **kwargs)


def _run(code: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, "<doc snippet>", "exec"), {"__name__": "__doc__", "open": _utf8_open})
    return out.getvalue()


def _expected(code: str) -> list[str]:
    """The values in the ``# ...`` comment that ends a ``print`` line, in order."""
    return [m.group(1).strip() for m in re.finditer(r"^print\(.*\)\s*#\s*(.+)$", code, flags=re.M)]


def test_analytics_quick_start_runs_and_matches_its_comments(monkeypatch):
    monkeypatch.chdir(ROOT)
    blocks = [b for b in _blocks("borrowing-analytics.md") if "create_core" in b]
    assert len(blocks) == 1
    out = _run(blocks[0]).strip().splitlines()
    want = _expected(blocks[0])
    assert len(want) == len(out) == 4, (want, out)
    for got, claimed in zip(out, want):
        assert got.replace("'", "").replace(" ", "") == claimed.replace("'", "").replace(" ", "")


def test_sql_rules_snippets_run(tmp_path, monkeypatch):
    pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    monkeypatch.chdir(ROOT)
    blocks = [b for b in _blocks("borrowing-sql.md") if "duckdb" in b]
    assert len(blocks) == 2
    for code in blocks:
        # the Parquet replay writes to /tmp, which does not exist on Windows
        code = code.replace("/tmp/history.parquet", (tmp_path / "history.parquet").as_posix())
        out = _run(code)  # the Parquet block asserts parity itself
        if "print(" in code:
            assert out.strip() and "[]" not in out.split("{")[0], "the quick start returned no rows"
