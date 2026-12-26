"""Derive ``zone_satisfied_fraction`` for parity (site aggregate, never a generated point).

The FDD hook computes this from VAV ``zone_air_temperature`` samples (``sql/analytics/zone_satisfied_fraction.sql``).
Parity equipment is one AHU per row with that equipment's own zone sensor, so scope is per ``equipment_id`` with
``n_zones=1``. Band, gap and ``min_valid_share`` match the hook defaults (``zone_band.default_band``, MAX_GAP_HOURS,
zoneMinValidShare 0.5). Values are PERCENT 0-100 on the wire, like the hook after load.

Analytics imports are deferred so ``from open_fdd.parity import generate, compare`` stays stdlib-only.
"""
from __future__ import annotations

from typing import Any, Iterable

_PERCENT_SCALE = 100.0

#: History columns the generator must not emit; parity derives them like the FDD hook.
DERIVED_HISTORY_COLUMNS = frozenset({"zone_satisfied_fraction"})


def parity_step_seconds(dataset, default: int = 300) -> int:
    """Poll step for adapters; mini fixtures (``SimpleNamespace``) omit ``step_seconds``."""
    return int(getattr(dataset, "step_seconds", default) or default)


def parity_zone_band() -> tuple[float, float]:
    """Occupied comfort band (degC, inclusive) used when the site has no saved calendar band."""
    from open_fdd.analytics.zone_band import default_band

    b = default_band()
    return b["lo_c"], b["hi_c"]


def _finite_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not (x == x and abs(x) != float("inf")):
        return None
    return x


def _zone_samples(equipment_id: str, rows: Iterable[dict[str, Any]]) -> list[tuple[str, int, float]]:
    out: list[tuple[str, int, float]] = []
    for row in rows:
        x = _finite_float(row.get("zone_air_temperature"))
        if x is None:
            continue
        out.append((equipment_id, int(row["ts"]), x))
    return out


def _rows_have_zone_temperature(rows: Iterable[dict[str, Any]]) -> bool:
    return any(_finite_float(r.get("zone_air_temperature")) is not None for r in rows)


def _rows_from_frame(df, equipment_id: str) -> list[dict[str, Any]]:
    """History-shaped rows on the frame index grid (epoch-aligned buckets included)."""
    if "zone_air_temperature" not in df.columns:
        return []
    return [
        {
            "equipment_id": equipment_id,
            "ts": int(t.timestamp() * 1000),
            "zone_air_temperature": _finite_float(df.at[t, "zone_air_temperature"]),
        }
        for t in df.index
    ]


def zone_satisfied_percent_by_ts(
    equipment_id: str,
    rows: list[dict[str, Any]],
    *,
    lo_c: float | None = None,
    hi_c: float | None = None,
) -> dict[int, float | None]:
    """``ts_ms -> PERCENT 0-100 | None`` for one equipment's history rows (grid = distinct row timestamps)."""
    from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
    from open_fdd.analytics.sql_zone_fraction import DEFAULT_MIN_VALID_SHARE, zone_satisfied_fraction_pandas

    if not rows or not _rows_have_zone_temperature(rows):
        return {}
    if lo_c is None or hi_c is None:
        lo_c, hi_c = parity_zone_band()
    grid = sorted({int(r["ts"]) for r in rows})
    samples = _zone_samples(equipment_id, rows)
    out = zone_satisfied_fraction_pandas(
        samples,
        grid,
        lo_c,
        hi_c,
        ELAPSED_MAX_GAP_SECONDS,
        n_zones=1,
        min_valid_share=DEFAULT_MIN_VALID_SHARE,
    )
    by_ts: dict[int, float | None] = {}
    for t_ms, frac in zip(out["t_ms"].tolist(), out["zone_satisfied_fraction"].tolist()):
        by_ts[int(t_ms)] = None if frac is None else float(frac) * _PERCENT_SCALE
    return by_ts


def apply_zone_satisfied_fraction_to_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a shallow copy of ``history`` with derived ``zone_satisfied_fraction`` on each row.

    Equipment with no ``zone_air_temperature`` samples keeps caller-supplied ``zone_satisfied_fraction``.
    """
    by_equip: dict[str, list[dict[str, Any]]] = {}
    for row in history:
        by_equip.setdefault(str(row["equipment_id"]), []).append(row)
    derived: dict[str, dict[int, float | None]] = {}
    for eid, rows in by_equip.items():
        if _rows_have_zone_temperature(rows):
            derived[eid] = zone_satisfied_percent_by_ts(eid, rows)
    out: list[dict[str, Any]] = []
    for row in history:
        r = dict(row)
        eid = str(r["equipment_id"])
        if eid in derived:
            r["zone_satisfied_fraction"] = derived[eid].get(int(r["ts"]))
        out.append(r)
    return out


def attach_zone_satisfied_fraction_to_frame(df, equipment_id: str):
    """Add derived ``zone_satisfied_fraction`` (PERCENT) from the frame grid and ``zone_air_temperature``.

    An existing ``zone_satisfied_fraction`` with values is left unchanged: the host derived it from the samples as polled.
    """
    if "zone_satisfied_fraction" in df.columns and df["zone_satisfied_fraction"].notna().any():
        return df
    if "zone_air_temperature" not in df.columns:
        return df
    rows = _rows_from_frame(df, equipment_id)
    if not _rows_have_zone_temperature(rows):
        return df
    by_ts = zone_satisfied_percent_by_ts(equipment_id, rows)
    df = df.copy()
    df["zone_satisfied_fraction"] = [by_ts.get(int(t.timestamp() * 1000)) for t in df.index]
    return df
