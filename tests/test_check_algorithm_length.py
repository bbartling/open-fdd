"""The reader's 20 line limit: the published notebooks keep it, and a block one line over fails."""
from __future__ import annotations

import json

import pytest

from scripts.check_algorithm_length import FOLDER, MAX_LINES, check, main


def _notebook(folder, kind: str, lines: int):
    text = "\n".join(f"x{i} = {i}" for i in range(lines))
    cell = {"cell_type": "code", "source": text} if kind == "code" else {"cell_type": "markdown", "source": f"Some text\n```{kind}\n{text}\n```"}
    (folder / "one.ipynb").write_text(json.dumps({"cells": [cell]}), encoding="utf-8")


@pytest.mark.parametrize("kind", ["sql", "python", "code"])
def test_one_line_over_the_limit_fails(tmp_path, capsys, kind):
    _notebook(tmp_path, kind, MAX_LINES)
    assert main([str(tmp_path)]) == 0
    _notebook(tmp_path, kind, MAX_LINES + 1)
    assert main([str(tmp_path)]) == 1
    assert f"{MAX_LINES + 1} lines" in capsys.readouterr().out


def test_an_empty_folder_is_not_a_pass(tmp_path):
    assert main([str(tmp_path)]) == 1


def test_the_published_notebooks_keep_the_limit():
    seen, problems = check(FOLDER)
    assert seen > 2 * 114 and problems == []
