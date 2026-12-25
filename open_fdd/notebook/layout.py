"""Fold long lines of the SQL and pandas shown in a notebook, so GitHub and Kaggle need no sideways scrolling.

Layout only: the SQL tokens and the Python syntax tree stay the same (tests/test_notebook_quality.py checks both).
"""
from __future__ import annotations

import ast
import re

MAX_WIDTH = 120
MAX_LINES = 20
_WIDTHS = (100, 110, MAX_WIDTH)
_SQL = (re.compile(r" (?=(?:AND|OR|WHEN|THEN|ELSE)\b)|(?<=,)"), re.compile(r" (?=(?:[-+*/<>]|>=|<=) )"))
_PY = (re.compile(r" (?=(?:[&|]|and|or) )"), re.compile(r"(?<=,) | (?=(?:if|else|for) )"), re.compile(r" (?=(?:[-+*/<>]|>=|<=) )"))


def _depths(line: str, comment: tuple[str, str] | None) -> list[int]:
    """Bracket depth at every character; -1 inside a string or a comment, where a line is never cut."""
    out, depth, quote, i = [], 0, "", 0
    while i < len(line):
        if comment and not quote and line.startswith(comment[0], i):
            end = line.find(comment[1], i + 2)
            end = len(line) if end < 0 else end + len(comment[1])
            out += [-1] * (end - i)
            i = end
            continue
        ch = line[i]
        if quote:
            out.append(-1)
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            out.append(-1)
            quote = ch
        else:
            depth -= ch in ")]}"
            out.append(max(depth, 0))
            depth += ch in "([{"
        i += 1
    return out


def _fold(line: str, width: int, breaks: tuple[re.Pattern, ...], *, comment=None, bracketed: bool = False) -> list[str]:
    """Cut at the outermost logical operator that fits, then at a comma, then at an arithmetic sign."""
    pad = line[: len(line) - len(line.lstrip())] + "    "
    out: list[str] = []
    while len(line) > width:
        depths = _depths(line, comment)
        low = 1 if bracketed and not out else 0     # Python may only break inside a bracket
        cut = 0
        for pattern in breaks:
            spots = [(depths[at], -m.start()) for m in pattern.finditer(line)
                     if len(pad) < m.start() <= width and depths[at := m.start() - (line[m.start() - 1] == ",")] >= low]
            if spots:
                cut = -min(spots)[1]
                break
        if not cut:
            break
        out.append(line[:cut].rstrip())
        line = pad + line[cut:].lstrip()
    return [*out, line]


def _best(text: str, fold) -> str:
    """The narrowest layout that keeps the block within MAX_LINES."""
    body = text.rstrip("\n")
    for width in _WIDTHS:
        out = "\n".join(fold(body, width))
        if out.count("\n") < MAX_LINES:
            break
    return out + "\n"


def wrap_sql(sql: str) -> str:
    # a squared setting is named once: 0.6 * 0.6 /* EPS */
    sql = re.sub(r"([\d.]+) (/\* \w+ \*/) \* \1 \2", r"\1 * \1 \2", sql)

    def fold(body: str, width: int) -> list[str]:
        out: list[str] = []
        for line in body.splitlines():
            line = re.sub(r"(?<=\S) {2,}", " ", line)
            out += [line] if line.lstrip().startswith("--") else _fold(line, width, _SQL, comment=("/*", "*/"))
        return out

    out = _best(sql, fold)
    return out if out.count("\n") <= MAX_LINES else _best(_join_short(sql), fold)


def _join_short(sql: str) -> str:
    """Pull a lone THEN, AND, END or WHERE, or the next column of a list, up onto the line before it."""
    out: list[str] = []
    for line in sql.splitlines():
        short = out and re.match(r"\s*(?:THEN|AND|END|WHERE)\b", line) and not out[-1].lstrip().startswith("--")
        column = out and re.fullmatch(r"\s*(?:SELECT )?[\w., ]+,", out[-1]) and re.fullmatch(r"\s*[\w., ]+,", line)
        if (short or column) and len(out[-1]) + len(line.strip()) < _WIDTHS[0]:
            out[-1] = f"{out[-1]} {line.strip()}"
        else:
            out.append(line)
    return "\n".join(out)


def _balanced(line: str) -> bool:
    return all(line.count(a) == line.count(b) for a, b in ("()", "[]", "{}"))


def wrap_python(src: str) -> str:
    frozen = {n for x in ast.walk(ast.parse(src)) if isinstance(x, (ast.Constant, ast.JoinedStr)) and x.end_lineno > x.lineno
              for n in range(x.lineno, x.end_lineno + 1)}

    def fold(body: str, width: int) -> list[str]:
        out: list[str] = []
        for number, line in enumerate(body.splitlines(), 1):
            if len(line) <= width or number in frozen or "# " in line:
                out.append(line)
                continue
            # a long mask or formula gets its own brackets, so it can break at its operators
            m = re.match(r"(\s*)(return |[\w, ]+ = |if )(.*?)(:?)$", line)
            if m and _balanced(line) and (m[2] == "if ") == bool(m[4]) and re.search(r" (?:[&|/*+-]|and|or|if) ", m[3]):
                line = f"{m[1]}{m[2]}({m[3]}){m[4]}"
            out += _fold(line, width, _PY, bracketed=True)
        return out

    return _best(src, fold)
