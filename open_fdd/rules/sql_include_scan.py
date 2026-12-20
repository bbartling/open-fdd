"""Find ``{{> fragment}}`` markers in SQL outside comments and quoted literals.

Shared by ``sql/fdd/render_rule.py`` (loaded by path) and ``open_fdd.notebook.render``.
Lexical scan: nested ``/* */``, line comments, standard and E single-quoted strings,
double-quoted identifiers, and PostgreSQL dollar-quoted strings.
"""
from __future__ import annotations

import re

_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class _MarkerMatch:
    __slots__ = ("_start", "_end", "_text")

    def __init__(self, start: int, end: int, text: str) -> None:
        self._start = start
        self._end = end
        self._text = text

    def start(self) -> int:
        return self._start

    def end(self) -> int:
        return self._end

    def group(self, index: int = 0) -> str:
        if index != 0:
            raise IndexError(index)
        return self._text


def include_name(marker: str) -> str:
    """Parse the fragment name from a full ``{{> name}}`` marker."""
    return marker[3:-2].strip()


def _is_e_string_prefix(text: str, quote_index: int) -> bool:
    if quote_index < 1 or text[quote_index - 1] not in "Ee":
        return False
    if quote_index < 2:
        return True
    prev = text[quote_index - 2]
    return not (prev.isalnum() or prev == "_")


def _unquoted_identifier_end(text: str, i: int, n: int) -> int:
    """End index of a PostgreSQL unquoted identifier starting at ``i`` (``[A-Za-z_][A-Za-z0-9_$]*``)."""
    if i >= n or not (text[i].isalpha() or text[i] == "_"):
        return i
    j = i + 1
    while j < n and (text[j].isalnum() or text[j] in "_$"):
        j += 1
    return j


def _skip_between_adjacent_string_parts(text: str, j: int, n: int) -> tuple[int, bool]:
    """Skip whitespace and ``--`` line comments; return whether a newline was crossed."""
    saw_nl = False
    while j < n:
        if text[j].isspace():
            if text[j] in "\n\r":
                saw_nl = True
            j += 1
            continue
        if text.startswith("--", j):
            j += 2
            while j < n and text[j] not in "\n\r":
                j += 1
            continue
        break
    return j, saw_nl


def _dollar_tag_body_char(c: str) -> bool:
    """Characters legal in a PostgreSQL dollar-quote tag (not ``$``, comma, or whitespace)."""
    if c in "$,{} \t\n\r\v\f":
        return False
    return c.isalnum() or c == "_" or ord(c) > 127


def _dollar_delimiter(text: str, i: int) -> tuple[str, int] | None:
    """Return ``($delimiter$, end_index)`` when ``text[i]`` opens a dollar quote."""
    n = len(text)
    if i >= n or text[i] != "$":
        return None
    j = i + 1
    while j < n and text[j] != "$":
        if not _dollar_tag_body_char(text[j]):
            return None
        j += 1
    if j >= n or text[j] != "$":
        return None
    return text[i : j + 1], j + 1


def _try_parse_include_marker(text: str, i: int) -> tuple[_MarkerMatch | None, str | None]:
    """Parse one structural include at ``i``, or return an error kind (``malformed``/``unclosed``)."""
    if not text.startswith("{{>", i):
        return None, None
    close = text.find("}}", i + 3)
    if close == -1:
        return None, "unclosed"
    inner = text[i + 3 : close]
    name = inner.strip()
    marker = text[i : close + 2]
    if not _INCLUDE_NAME_RE.fullmatch(name):
        return None, "malformed"
    return _MarkerMatch(i, close + 2, marker), None


def _advance_lex(text: str, i: int, state: dict) -> int:
    """Return next index after consuming one lexical unit starting at ``i`` (code only)."""
    n = len(text)
    block_depth = state["block_depth"]
    if block_depth:
        if text.startswith("/*", i):
            state["block_depth"] += 1
            return i + 2
        if text.startswith("*/", i):
            state["block_depth"] = max(0, state["block_depth"] - 1)
            return i + 2
        return i + 1
    if state["dollar_tag"] is not None:
        tag = state["dollar_tag"]
        if text.startswith(tag, i):
            state["dollar_tag"] = None
            return i + len(tag)
        return i + 1
    if state["in_single"]:
        if state["e_string"] and text[i] == "\\" and i + 1 < n:
            return i + 2
        if text[i] == "'":
            if i + 1 < n and text[i + 1] == "'":
                return i + 2
            j, saw_nl = _skip_between_adjacent_string_parts(text, i + 1, n)
            if state["e_string"] and saw_nl and j < n and text[j] == "'":
                return j + 1
            state["in_single"] = False
            state["e_string"] = False
            return i + 1
        return i + 1
    if state["in_double"]:
        if text[i] == '"':
            if i + 1 < n and text[i + 1] == '"':
                return i + 2
            state["in_double"] = False
            return i + 1
        return i + 1
    if text.startswith("/*", i):
        state["block_depth"] = 1
        return i + 2
    if text.startswith("--", i):
        j = i + 2
        while j < n and text[j] not in "\n\r":
            j += 1
        return j + 1 if j < n else n
    if text[i] == "'":
        state["in_single"] = True
        state["e_string"] = _is_e_string_prefix(text, i)
        return i + 1
    if text[i] == '"':
        state["in_double"] = True
        return i + 1
    id_end = _unquoted_identifier_end(text, i, n)
    if id_end > i:
        return id_end
    delim = _dollar_delimiter(text, i)
    if delim is not None:
        state["dollar_tag"] = delim[0]
        return delim[1]
    return i + 1


def structural_include_markers(text: str):
    """Yield matches for each structural ``{{> name}}`` in ``text``."""
    n = len(text)
    state = {"block_depth": 0, "in_single": False, "in_double": False, "e_string": False, "dollar_tag": None}
    i = 0
    while i < n:
        if (
            state["block_depth"] == 0
            and not state["in_single"]
            and not state["in_double"]
            and state["dollar_tag"] is None
            and text.startswith("{{>", i)
        ):
            match, err = _try_parse_include_marker(text, i)
            if err == "malformed":
                close = text.find("}}", i + 3)
                i = (close + 2) if close != -1 else i + 3
                continue
            if match is not None:
                yield match
                i = match.end()
                continue
        next_i = _advance_lex(text, i, state)
        if next_i <= i:
            i += 1
        else:
            i = next_i


def leftover_structural_include_error(text: str, source_name: str) -> str | None:
    """Return an error when structural SQL still has a malformed or partial ``{{>`` marker."""
    for match in structural_include_markers(text):
        name = include_name(match.group())
        if not _INCLUDE_NAME_RE.fullmatch(name):
            return f"malformed include {match.group()!r} in {source_name}"
    n = len(text)
    state = {"block_depth": 0, "in_single": False, "in_double": False, "e_string": False, "dollar_tag": None}
    i = 0
    while i < n:
        if (
            state["block_depth"] == 0
            and not state["in_single"]
            and not state["in_double"]
            and state["dollar_tag"] is None
            and text.startswith("{{>", i)
        ):
            match, err = _try_parse_include_marker(text, i)
            if err == "unclosed":
                return f"unclosed or leftover include marker in {source_name}"
            if err == "malformed":
                close = text.find("}}", i + 3)
                fragment = text[i : close + 2] if close != -1 else text[i : i + 40]
                return f"malformed include {fragment!r} in {source_name}"
            if match is not None:
                i = match.end()
                continue
        next_i = _advance_lex(text, i, state)
        if next_i <= i:
            i += 1
        else:
            i = next_i
    return None
