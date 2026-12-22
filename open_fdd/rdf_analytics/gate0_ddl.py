"""Gate 0 DDL for RDF analytics pilots (canonical contract: ``open_fdd.rdf_bindings``)."""
from __future__ import annotations

import re
from typing import Any

from open_fdd.analytics.sql_anomaly import normalize_engine
from open_fdd.rdf_bindings.ingest import CONTRACT_DIR, apply_portable_ddl as _apply_duckdb_ddl, load_gate0_schema


def contract_version() -> str:
    return str(load_gate0_schema()["contract_version"])


def portable_ddl_text() -> str:
    return (CONTRACT_DIR / "rdf_tables_portable.sql").read_text(encoding="utf-8")


def apply_portable_ddl(conn: Any, *, engine: str = "duckdb") -> None:
    engine = normalize_engine(engine)
    if engine == "duckdb":
        _apply_duckdb_ddl(conn)
        return
    for stmt in portable_ddl_text().split(";"):
        text = stmt.strip()
        if not text:
            continue
        body = re.sub(r"--[^\n]*", "", text).strip()
        if not body:
            continue
        if re.search(r"\bCREATE\s+SCHEMA\b", body, re.I) or re.search(r"\bCREATE\s+INDEX\b", body, re.I):
            continue
        text = (
            text.replace("DOUBLE PRECISION", "REAL")
            .replace("DOUBLE", "REAL")
            .replace("BOOLEAN", "INTEGER")
            .replace("TIMESTAMPTZ", "TEXT")
        )
        conn.execute(text)
