"""Portable Gate 0 DDL paths and apply helper (shared with #2138)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CONTRACT_DIR = Path(__file__).resolve().parent / "contract"
PORTABLE_DDL = CONTRACT_DIR / "rdf_tables_portable.sql"
GATE0_SCHEMA = CONTRACT_DIR / "gate0_schema.json"


def load_gate0_schema() -> dict[str, Any]:
    return json.loads(GATE0_SCHEMA.read_text(encoding="utf-8"))


def apply_portable_ddl(con) -> None:
    con.execute(PORTABLE_DDL.read_text(encoding="utf-8"))
