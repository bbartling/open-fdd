"""Expand fault rule templates at a fixed git SHA (rules + fragments from object db)."""
from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRAGMENTS_PREFIX = "sql/fdd/postgres/fragments/"
RULES_PREFIX = "sql/fdd/postgres/rules/"

_INCLUDE_MARKER_RE = re.compile(r"\{\{>[^}]*\}\}")
_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def git_show(path: str, sha: str) -> str:
    return subprocess.check_output(["git", "show", f"{sha}:{path}"], text=True, cwd=ROOT)


def _strip_fragment_header(text: str) -> str:
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped == "" or stripped.startswith("--"):
            i += 1
            continue
        break
    return "".join(lines[i:]).rstrip("\n")


@lru_cache(maxsize=16)
def fragment_bodies_at_sha(sha: str) -> dict[str, str]:
    listing = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", sha, FRAGMENTS_PREFIX],
        text=True,
        cwd=ROOT,
    )
    bodies: dict[str, str] = {}
    for rel in listing.splitlines():
        if not rel.endswith(".sql"):
            continue
        name = Path(rel).stem
        raw = git_show(rel, sha)
        bodies[name] = _strip_fragment_header(raw)
    return bodies


def expand_includes_at_sha(text: str, sha: str, source_name: str, fragments: dict[str, str] | None = None) -> str:
    frags = fragments if fragments is not None else fragment_bodies_at_sha(sha)
    result = text
    for _ in range(32):
        if "{{>" not in result:
            return result
        matches = list(_INCLUDE_MARKER_RE.finditer(result))
        if not matches:
            raise ValueError(f"unclosed include marker in {source_name}")
        out, pos = [], 0
        for match in matches:
            out.append(result[pos : match.start()])
            marker = match.group(0)
            name = marker[3:-2].strip()
            if not _INCLUDE_NAME_RE.fullmatch(name):
                raise ValueError(f"malformed include {marker!r} in {source_name}")
            body = frags.get(name)
            if body is None:
                raise ValueError(f"unknown fragment {name!r} at {sha} for {source_name}")
            out.append(body)
            pos = match.end()
        out.append(result[pos:])
        result = "".join(out)
    raise ValueError(f"include expansion depth exceeded for {source_name}")


def expanded_fault_lines_at_sha(rule_file: str, sha: str) -> list[str]:
    """Non-comment lines of fully expanded SQL for ``rule_file`` at ``sha``."""
    src = git_show(f"{RULES_PREFIX}{rule_file}", sha)
    expanded = expand_includes_at_sha(src, sha, rule_file, fragments=fragment_bodies_at_sha(sha))
    return [ln.rstrip() for ln in expanded.splitlines() if ln.strip() and not ln.strip().startswith("--")]


def sql_normalized_tokens(lines: list[str]) -> list[str]:
    """Tokenize expanded SQL for provenance compares (ignore line breaks and outer whitespace)."""
    import re as _re

    text = " ".join(ln.strip() for ln in lines)
    return _re.findall(
        r"\{\{[^}]+\}\}|::|[A-Za-z_][A-Za-z0-9_]*|'(?:[^']|'')*'|-?\d+(?:\.\d+)?|<>|<=|>=|!=|==|[(),.*;=<>+\-/]|%|\|\||&&",
        text,
    )
