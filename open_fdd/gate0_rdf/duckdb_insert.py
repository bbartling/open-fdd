"""Insert portable Gate 0 table rows (same column order as #2138 Shifty materialization)."""
from __future__ import annotations

from typing import Any, Iterable, Mapping


def insert_rows(conn: Any, table: str, rows: Iterable[Mapping[str, Any]]) -> None:
    rows = list(rows)
    if not rows:
        return
    cols = list(rows[0].keys())
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    for row in rows:
        conn.execute(
            f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})",
            [row[c] for c in cols],
        )
