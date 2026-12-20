"""Find ``{{> fragment}}`` markers in SQL outside comments and quoted literals.

Shared by ``sql/fdd/render_rule.py`` (loaded by path) and ``open_fdd.notebook.render``.
"""
from __future__ import annotations

import re

_INCLUDE_MARKER_RE = re.compile(r"\{\{>[^{}]*\}\}")
_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def include_name(marker: str) -> str:
    """Parse the fragment name from a full ``{{> name}}`` marker."""
    return marker[3:-2].strip()


def structural_include_markers(text: str):
    """Yield regex matches for each structural (active) include marker in ``text``."""
    i = 0
    n = len(text)
    in_single = in_double = in_block = False
    while i < n:
        if in_block:
            end = text.find("*/", i)
            if end == -1:
                return
            i = end + 2
            in_block = False
            continue
        if in_single:
            if text[i] == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            if text[i] == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_double = False
            i += 1
            continue
        if text[i : i + 2] == "/*":
            in_block = True
            i += 2
            continue
        if text[i : i + 2] == "--":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if text[i] == "'":
            in_single = True
            i += 1
            continue
        if text[i] == '"':
            in_double = True
            i += 1
            continue
        if text[i : i + 2] == "{{":
            match = _INCLUDE_MARKER_RE.match(text, i)
            if match:
                yield match
                i = match.end()
                continue
        i += 1


def leftover_structural_include_error(text: str, source_name: str) -> str | None:
    """Return an error message when structural SQL still has a partial or unknown ``{{>`` marker."""
    for match in structural_include_markers(text):
        marker = match.group(0)
        name = include_name(marker)
        if not _INCLUDE_NAME_RE.fullmatch(name):
            return f"malformed include {marker!r} in {source_name}"
    i = 0
    n = len(text)
    in_single = in_double = in_block = False
    while i < n:
        if in_block:
            end = text.find("*/", i)
            if end == -1:
                return None
            i = end + 2
            in_block = False
            continue
        if in_single:
            if text[i] == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            if text[i] == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_double = False
            i += 1
            continue
        if text[i : i + 2] == "/*":
            in_block = True
            i += 2
            continue
        if text[i : i + 2] == "--":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if text[i] == "'":
            in_single = True
            i += 1
            continue
        if text[i] == '"':
            in_double = True
            i += 1
            continue
        if text[i : i + 2] == "{{" and i + 2 < n and text[i + 2] == ">":
            tail = text[i + 3 : i + 80]
            if "}}" not in tail:
                return f"unclosed or leftover include marker in {source_name}"
        i += 1
    return None
