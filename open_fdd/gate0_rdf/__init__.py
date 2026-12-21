"""Canonical Gate 0 RDF-to-SQL portable contract (5.2.0-gate0.2, shared with #2138 / #2142)."""
from __future__ import annotations

import json
from importlib import resources
from typing import Any

CONTRACT_VERSION = "5.2.0-gate0.2"
EQUIPMENT_SUBJECT_SENTINEL = ""


def load_gate0_schema() -> dict[str, Any]:
    raw = resources.files("open_fdd.gate0_rdf.contract").joinpath("gate0_schema.json").read_text(encoding="utf-8")
    doc = json.loads(raw)
    if doc.get("contract_version") != CONTRACT_VERSION:
        raise ValueError(f"expected contract_version {CONTRACT_VERSION!r}")
    return doc


def portable_ddl_text() -> str:
    return resources.files("open_fdd.gate0_rdf.contract").joinpath("rdf_tables_portable.sql").read_text(encoding="utf-8")


def apply_portable_ddl(conn: Any, *, engine: str = "duckdb") -> None:
    import re

    from open_fdd.analytics.sql_anomaly import normalize_engine

    engine = normalize_engine(engine)
    for stmt in portable_ddl_text().split(";"):
        text = stmt.strip()
        if not text:
            continue
        body = re.sub(r"--[^\n]*", "", text).strip()
        if not body:
            continue
        if engine == "sqlite":
            if re.search(r"\bCREATE\s+SCHEMA\b", body, re.I) or re.search(r"\bCREATE\s+INDEX\b", body, re.I):
                continue
            text = (
                text.replace("DOUBLE PRECISION", "REAL")
                .replace("DOUBLE", "REAL")
                .replace("BOOLEAN", "INTEGER")
                .replace("TIMESTAMPTZ", "TEXT")
            )
        conn.execute(text)
