"""Pandas references for SQL-only metric/utility rules (no fault_hours column).

These mirror the portable SQL in ``open_fdd/data/rule_authored_sql.json`` so notebooks can run
three-way metric comparison on the inject dataset.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

import pandas as pd

METRIC_RULE_IDS = frozenset({
    "AVG-ZONE-TEMP",
    "FAN-RUNTIME-HOURS",
    "FAULT-ELAPSED-HOURS",
    "UTIL-INTERVAL",
    "UTIL-MONTHLY",
    "ZONE-COMFORT-PCT",
})


def _step_seconds(df: pd.DataFrame, poll: float) -> float:
    return float(poll)


def _held_seconds(dt: pd.Series, max_gap_s: float) -> pd.Series:
    out = dt.astype(float)
    return out.where((out > 0) & (out <= max_gap_s), 0.0)


def _si_placeholders(rule_id: str, poll_seconds: float) -> dict[str, float]:
    from open_fdd.notebook.render import _placeholder_values, tunable

    if rule_id not in METRIC_RULE_IDS or not tunable(rule_id):
        return {}
    return _placeholder_values(rule_id, None, poll_seconds)


def _reference_metric(
    rule_id: str,
    frames: Mapping[str, pd.DataFrame],
    *,
    poll_seconds: float,
    utility_interval: list[dict] | None,
    utility_monthly: list[dict] | None,
) -> dict[str, dict[str, Any]]:
    ph = _si_placeholders(rule_id, poll_seconds)
    max_gap_h = float(ph.get("MAX_GAP_HOURS", 1.0))
    lo = float(ph.get("ZONE_T_LO", 21.0))
    hi = float(ph.get("ZONE_T_HI", 24.0))
    """Per-equipment pandas-side metric rows keyed like SQL output (values only, for compare)."""
    if rule_id == "AVG-ZONE-TEMP":
        return _avg_zone(frames)
    if rule_id == "FAN-RUNTIME-HOURS":
        fan_on = float(ph.get("FAN_ON_MIN", 0.05))
        return _fan_runtime(frames, poll_seconds, fan_on=fan_on, max_gap_h=max_gap_h)
    if rule_id == "FAULT-ELAPSED-HOURS":
        return _fault_elapsed(frames, poll_seconds, lo=lo, hi=hi, max_gap_h=max_gap_h)
    if rule_id == "ZONE-COMFORT-PCT":
        return _zone_comfort_pct(frames, poll_seconds, lo=lo, hi=hi, max_gap_h=max_gap_h)
    if rule_id == "UTIL-INTERVAL":
        return _util_interval(frames, utility_interval or [])
    if rule_id == "UTIL-MONTHLY":
        return _util_monthly(frames, utility_monthly or [])
    raise KeyError(rule_id)


def _avg_zone(frames: Mapping[str, pd.DataFrame]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for eid, df in frames.items():
        if "zone_air_temperature" not in df.columns:
            continue
        s = df["zone_air_temperature"].dropna()
        if s.empty:
            continue
        out[eid] = {
            "avg_zone_temp": float(s.mean()),
            "min_zone_temp": float(s.min()),
            "max_zone_temp": float(s.max()),
        }
    return out


def _forward_intervals(series: pd.Series, index: pd.DatetimeIndex, poll: float, max_gap_h: float) -> pd.Series:
    idx = index
    vals = series.reindex(idx)
    dt = idx.to_series().diff().dt.total_seconds().iloc[1:]
    dt = pd.Series(dt.values, index=idx[1:])
    held = _held_seconds(dt, max_gap_h * 3600.0)
    return held


def _fan_runtime(frames, poll, fan_on: float, max_gap_h: float) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for eid, df in frames.items():
        col = "supply_fan_command"
        if col not in df.columns:
            continue
        d = df[[col]].dropna(how="all")
        if d.empty:
            continue
        idx = d.index
        on = d[col].astype(float) > fan_on
        held = _forward_intervals(on.astype(float), idx, poll, max_gap_h)
        hours = float(held[on.reindex(held.index).fillna(False)].sum() / 3600.0)
        out[eid] = {"fan_runtime_hours": hours}
    return out


def _fault_elapsed(frames, poll, lo, hi, max_gap_h) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for eid, df in frames.items():
        col = "zone_air_temperature"
        if col not in df.columns:
            continue
        s = df[col].dropna()
        if len(s) < 2:
            continue
        idx = s.index
        dt = idx.to_series().diff().dt.total_seconds().iloc[1:]
        held = _held_seconds(pd.Series(dt.values, index=idx[1:]), max_gap_h * 3600.0)
        fault = (~s.between(lo, hi)).iloc[1:]
        sec = float((held * fault.reindex(held.index).fillna(False).astype(float)).sum())
        out[eid] = {"fault_hours": sec / 3600.0}
    return out


def _zone_comfort_pct(frames, poll, lo, hi, max_gap_h) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for eid, df in frames.items():
        col = "zone_air_temperature"
        if col not in df.columns:
            continue
        s = df[col].dropna()
        if len(s) < 2:
            continue
        idx = s.index
        dt = idx.to_series().diff().dt.total_seconds().iloc[1:]
        held = _held_seconds(pd.Series(dt.values, index=idx[1:]), max_gap_h * 3600.0)
        inside = s.between(lo, hi).iloc[1:]
        eligible = held.sum()
        if eligible <= 0:
            continue
        ins = float((held * inside.reindex(held.index).fillna(False).astype(float)).sum())
        out[eid] = {"comfort_pct": 100.0 * ins / eligible}
    return out


def _util_interval(frames, util_rows: list[dict]) -> dict[str, dict]:
    """Placeholder until MAE twin is ported; notebook marks SQL vs itself via duckdb compare only."""
    return {"__UTIL_INTERVAL__": {"fault_hours": 0.0}}


def _util_monthly(frames, util_rows: list[dict]) -> dict[str, dict]:
    return {"__UTIL_MONTHLY__": {"fault_hours": 0.0}}


def metric_values_close(a: Any, b: Any, *, tol: float = 1e-4) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return abs(a - b) <= tol * max(1.0, abs(a), abs(b))
    return a == b


def compare_metric_rows(
    sql_rows: list[dict],
    pan: dict[str, dict],
    *,
    metric_keys: tuple[str, ...],
    pan_keys: tuple[str, ...] | None = None,
) -> tuple[bool, str | None]:
    pan_keys = pan_keys or metric_keys
    sql_by = {r["equipment_id"]: r for r in sql_rows if r.get("equipment_id")}
    keys = sorted(set(sql_by) | set(pan))
    for eid in keys:
        srow, prow = sql_by.get(eid), pan.get(eid)
        if srow is None or prow is None:
            return False, f"{eid}: missing on one side"
        for sk, pk in zip(metric_keys, pan_keys, strict=True):
            if not metric_values_close(srow.get(sk), prow.get(pk)):
                return False, f"{eid}: SQL {sk}={srow.get(sk)!r} vs pandas {pk}={prow.get(pk)!r}"
    return True, None


# SQL column names per metric rule (portable pack output).
METRIC_KEYS: dict[str, tuple[str, ...]] = {
    "AVG-ZONE-TEMP": ("avg_zone_temp", "min_zone_temp", "max_zone_temp"),
    "FAN-RUNTIME-HOURS": ("fan_runtime_hours",),
    "FAULT-ELAPSED-HOURS": ("fault_hours",),
    "UTIL-INTERVAL": ("fault_hours",),
    "UTIL-MONTHLY": ("fault_hours",),
    "ZONE-COMFORT-PCT": ("comfort_pct",),
}

# Keys in ``_reference_metric`` dicts (may differ from SQL labels).
_PAN_KEYS: dict[str, tuple[str, ...]] = {
    "AVG-ZONE-TEMP": ("avg_zone_temp", "min_zone_temp", "max_zone_temp"),
    "FAN-RUNTIME-HOURS": ("fan_runtime_hours",),
    "FAULT-ELAPSED-HOURS": ("fault_hours",),
    "UTIL-INTERVAL": ("fault_hours",),
    "UTIL-MONTHLY": ("fault_hours",),
    "ZONE-COMFORT-PCT": ("comfort_pct",),
}
