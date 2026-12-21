"""Collapse duplicate (equipment_id, timestamp_utc) scratch history rows once at load (#1904).

The input contract is one row per equipment and timestamp. The pandas reference sorts by time and keeps the
last duplicate; for identical copies (edge parity profile) per-column MAX matches that reference and the
production DuckDB path (``max`` per role in ``viewHistory``).
"""
from __future__ import annotations

import math
from typing import Callable, Sequence


def quote_id(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def history_rows_drop_nonfinite_energy(rows: list[dict]) -> list[dict]:
    """Drop history rows whose ``electric_energy`` or ``electric_power`` is present but nonfinite.

    Matches ``metric_twins._bas_kwh_series`` (a bad energy cell drops the row; power is not a fallback).
    DataFusion ``MAX(-inf)`` would clamp to ``-DBL_MAX`` otherwise (#2124 UTIL-MONTHLY).
    """
    if not rows:
        return rows
    out: list[dict] = []
    for row in rows:
        keep = True
        for key in ("electric_energy", "electric_power"):
            if key not in row or row[key] is None:
                continue
            try:
                if not math.isfinite(float(row[key])):
                    keep = False
                    break
            except (TypeError, ValueError):
                keep = False
                break
        if keep:
            out.append(row)
    return out


def dedup_select_sql(
    columns: Sequence[dict],
    *,
    source: str = "history",
    quote: Callable[[str], str] | None = None,
) -> str:
    """Portable ``GROUP BY equipment_id, timestamp_utc`` with ``MAX`` per role column."""
    q = quote or quote_id
    roles = [c for c in columns if c["name"] not in ("equipment_id", "timestamp_utc")]
    parts = [q("equipment_id"), q("timestamp_utc")]
    for col in roles:
        name = q(col["name"])
        parts.append(f"MAX({name}) AS {name}")
    return f"SELECT {', '.join(parts)}\nFROM {source}\nGROUP BY {q('equipment_id')}, {q('timestamp_utc')}"


def dedup_sensor_select_sql(
    columns: Sequence[dict],
    *,
    source: str = "sensor_history",
    quote: Callable[[str], str] | None = None,
) -> str:
    q = quote or quote_id
    parts = [
        q("equipment_id"),
        q("series_id"),
        f"MAX({q('sensor_role')}) AS {q('sensor_role')}",
        f"MAX({q('unit')}) AS {q('unit')}",
        q("timestamp_utc"),
        f"MAX({q('value')}) AS {q('value')}",
    ]
    return (
        f"SELECT {', '.join(parts)}\n"
        f"FROM {source}\n"
        f"GROUP BY {q('equipment_id')}, {q('series_id')}, {q('timestamp_utc')}"
    )


def apply_history_dedup_sql(table: str, select_sql: str, *, quote: Callable[[str], str] | None = None) -> list[str]:
    """Statements that replace ``table`` with the deduped rows."""
    q = quote or quote_id
    staged = f"{table}_dedup"
    return [
        f"CREATE TABLE {q(staged)} AS {select_sql}",
        f"DROP TABLE {q(table)}",
        f"ALTER TABLE {q(staged)} RENAME TO {q(table)}",
    ]
