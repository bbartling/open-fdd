"""Load sql/fdd JSON shipped inside ``open_fdd.data`` (wheel-safe; repo fallback in dev)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_PKG = Path(__file__).resolve().parents[1]
_REPO = Path(__file__).resolve().parents[2]


def load_json(filename: str) -> dict[str, Any]:
    p = _PKG / "data" / filename
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads((_REPO / "sql" / "fdd" / filename).read_text(encoding="utf-8"))
