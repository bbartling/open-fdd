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


def _utility_scalar_finite(raw: object) -> bool | None:
    if raw is None:
        return None
    try:
        return math.isfinite(float(raw))
    except (TypeError, ValueError):
        return False


def parity_prepared_history(history: list[dict]) -> list[dict]:
    """Zone fractions then energy-first utility sanitization before MAX dedup (#2124)."""
    from open_fdd.parity.zone_fraction import apply_zone_satisfied_fraction_to_history

    return history_strip_invalid_utility_fields(apply_zone_satisfied_fraction_to_history(history))


def history_strip_invalid_utility_fields(rows: list[dict]) -> list[dict]:
    """Clear bad utility cells on history rows; keep zone and other roles.

    Energy-first, matching ``metric_twins._bas_kwh_series``: present nonfinite
    ``electric_energy`` clears both utility columns (no power fallback). Nonfinite
    ``electric_power`` is cleared only when energy is absent. Used before DataFusion
    dedup so ``MAX(-inf)`` does not clamp (#2124) without removing whole rows.
    """
    if not rows:
        return rows
    out: list[dict] = []
    for row in rows:
        r = dict(row)
        e_raw, p_raw = r.get("electric_energy"), r.get("electric_power")
        e_ok = _utility_scalar_finite(e_raw)
        p_ok = _utility_scalar_finite(p_raw)
        if e_raw is not None and not e_ok:
            r["electric_energy"] = None
            r["electric_power"] = None
        elif e_raw is None and p_raw is not None and not p_ok:
            r["electric_power"] = None
        out.append(r)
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
