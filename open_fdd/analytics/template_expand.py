"""Expand {{> fragment}} markers in packaged analytics SQL (wheel-safe)."""
from __future__ import annotations

import json
import re
from importlib import resources

_INCLUDE_MARKER_RE = re.compile(r"\{\{>[^}]*\}\}")
_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _fragments() -> dict[str, str]:
    raw = resources.files("open_fdd").joinpath("data/analytics_fragments.json").read_text(encoding="utf-8")
    doc = json.loads(raw)
    return doc.get("fragments") or {}


def expand_template(text: str, source_name: str, *, strip_comments: bool = True) -> str:
    """Expand ``{{> }}`` includes, then optionally drop ``--`` comment lines (before ``str.format``)."""
    expanded = expand_includes(text, source_name)
    if not strip_comments:
        return expanded
    return "\n".join(ln for ln in expanded.splitlines() if not ln.lstrip().startswith("--"))


def expand_includes(text: str, source_name: str) -> str:
    frags = _fragments()
    out, pos = [], 0
    for match in _INCLUDE_MARKER_RE.finditer(text):
        out.append(text[pos : match.start()])
        name = match.group(0)[3:-2].strip()
        if not _INCLUDE_NAME_RE.fullmatch(name):
            raise ValueError(f"malformed include {match.group(0)!r} in {source_name}")
        body = frags.get(name)
        if body is None:
            raise ValueError(f"unknown analytics fragment {name!r} in {source_name}")
        if "{{>" in body:
            raise ValueError(f"nested include in analytics fragment {name!r}")
        out.append(body.rstrip("\n"))
        pos = match.end()
    out.append(text[pos:])
    result = "".join(out)
    if "{{>" in result:
        raise ValueError(f"leftover include marker in {source_name}")
    return result
