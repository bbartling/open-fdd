"""Expand {{> fragment}} includes under sql/rdf_analytics (one level)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRAGMENTS_DIR = ROOT / "fragments"
_INCLUDE_MARKER_RE = re.compile(r"\{\{>[^}]*\}\}")
_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def expand_includes(text: str, source_name: str) -> str:
    out, pos = [], 0
    for match in _INCLUDE_MARKER_RE.finditer(text):
        out.append(text[pos : match.start()])
        name = match.group(0)[3:-2].strip()
        if not _INCLUDE_NAME_RE.fullmatch(name):
            raise ValueError(f"malformed include {match.group(0)!r} in {source_name}")
        path = FRAGMENTS_DIR / f"{name}.sql"
        if path.resolve().parent != FRAGMENTS_DIR.resolve() or not path.is_file():
            raise ValueError(f"unknown fragment {name!r} included from {source_name}")
        body = path.read_text(encoding="utf-8").splitlines()
        while body and (not body[0].strip() or body[0].lstrip().startswith("--")):
            body.pop(0)
        frag = "\n".join(body).rstrip("\n")
        if "{{>" in frag:
            raise ValueError(f"nested include in fragment {name!r}")
        out.append(frag)
        pos = match.end()
    out.append(text[pos:])
    return "".join(out)


def expand_template(text: str, source_name: str) -> str:
    expanded = expand_includes(text, source_name)
    return "\n".join(ln for ln in expanded.splitlines() if not ln.lstrip().startswith("--"))
