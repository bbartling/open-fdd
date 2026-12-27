#!/usr/bin/env python3
"""Every algorithm a reader sees is 20 lines or shorter: the SQL and pandas blocks and the code cells of the published notebooks.

Standard library only, so the workflow needs no install and answers in seconds. The authored SQL files have their own 10 to 20 line
check (``scripts/check_authored_sql_lines.py``); the same workflow runs both.

    python scripts/check_algorithm_length.py [folder]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "examples" / "notebooks"
MAX_LINES = 20
MAX_WIDTH = 120
BLOCK = re.compile(r"```(sql|python)\n(.*?)\n```", re.S)


def blocks(notebook: dict) -> list[tuple[str, str]]:
    """``(what, source)`` of every algorithm block and code cell."""
    out = []
    for cell in notebook["cells"]:
        source = "".join(cell["source"])
        if cell["cell_type"] == "code":
            out.append(("code cell", source))
        elif cell["cell_type"] == "markdown":
            out += [(f"{lang} block", text) for lang, text in BLOCK.findall(source)]
    return out


def check(folder: Path) -> tuple[int, list[str]]:
    """Number of blocks read, and one line per block that is too long or too wide."""
    seen, problems = 0, []
    for path in sorted(folder.rglob("*.ipynb")):
        for what, source in blocks(json.loads(path.read_text(encoding="utf-8"))):
            seen += 1
            lines = source.splitlines()
            width = max(map(len, lines), default=0)
            if len(lines) > MAX_LINES or (what != "code cell" and width > MAX_WIDTH):
                problems.append(f"{path.relative_to(folder)}: {what} has {len(lines)} lines, {width} characters wide: {lines[0][:60]}")
    return seen, problems


def main(argv: list[str]) -> int:
    seen, problems = check(Path(argv[0]) if argv else FOLDER)
    if not seen:
        print("no notebook blocks found")
        return 1
    print("\n".join(problems) or f"{seen} blocks, all at most {MAX_LINES} lines and {MAX_WIDTH} characters wide")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
