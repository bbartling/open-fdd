"""Pandas references for SQL-only metric/utility rules (no fault_hours column).

These mirror ``open_fdd.parity.metric_twins`` so notebooks run the same oracle as parity tests.
"""
from __future__ import annotations

import math
from typing import Any, Mapping

from open_fdd.parity.metric_ids import METRIC_RULE_IDS as _PARITY_METRIC_IDS
from open_fdd.parity.metric_twins import reference_metric_rule

METRIC_RULE_IDS = frozenset(_PARITY_METRIC_IDS)

_SQL_OUT_KEY: dict[str, str] = {
    "AVG-ZONE-TEMP": "avg_zone_temp",
    "FAN-RUNTIME-HOURS": "fan_runtime_hours",
    "FAULT-ELAPSED-HOURS": "fault_hours",
    "ZONE-COMFORT-PCT": "comfort_pct",
    "UTIL-INTERVAL": "fault_hours",
    "UTIL-MONTHLY": "fault_hours",
}


def _params(rule_id: str, poll_seconds: float) -> dict[str, float]:
    from open_fdd.notebook.render import _placeholder_values, tunable

    if rule_id not in METRIC_RULE_IDS or not tunable(rule_id):
        return {}
    raw = _placeholder_values(rule_id, None, poll_seconds)
    params: dict[str, float] = {}
    for k, v in raw.items():
        params[k.lower()] = float(v)
    return params


def _reference_metric(
    rule_id: str,
    frames: Mapping[str, Any],
    *,
    poll_seconds: float,
    utility_interval: list[dict] | None,
    utility_monthly: list[dict] | None,
    history: list[dict] | None = None,
) -> dict[str, dict[str, Any]]:
    if rule_id == "AVG-ZONE-TEMP":
        out: dict[str, dict[str, Any]] = {}
        for eid, df in frames.items():
            col = "zone_air_temperature"
            if col not in df.columns:
                continue
            s = df[col].dropna()
            if s.empty:
                continue
            out[eid] = {
                "avg_zone_temp": float(s.mean()),
                "min_zone_temp": float(s.min()),
                "max_zone_temp": float(s.max()),
            }
        return out
    per = reference_metric_rule(
        rule_id,
        frames=frames,
        history=list(history or []),
        utility_interval=list(utility_interval or []),
        utility_monthly=list(utility_monthly or []),
        params=_params(rule_id, poll_seconds),
    )
    col = _SQL_OUT_KEY[rule_id]
    out: dict[str, dict[str, Any]] = {}
    for eid, row in per.items():
        out[eid] = {col: row["pandas"]}
    return out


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
    abs_tol: dict[str, float] | None = None,
) -> tuple[bool, str | None]:
    pan_keys = pan_keys or metric_keys
    sql_by = {r["equipment_id"]: r for r in sql_rows if r.get("equipment_id")}
    keys = sorted(set(sql_by) | set(pan))
    for eid in keys:
        srow, prow = sql_by.get(eid), pan.get(eid)
        if srow is None or prow is None:
            return False, f"{eid}: missing on one side"
        for sk, pk in zip(metric_keys, pan_keys, strict=True):
            a, b = srow.get(sk), prow.get(pk)
            tol = (abs_tol or {}).get(sk)
            if tol is not None and a is not None and b is not None:
                if abs(float(a) - float(b)) <= tol:
                    continue
            if not metric_values_close(a, b):
                return False, f"{eid}: SQL {sk}={a!r} vs pandas {pk}={b!r}"
    return True, None


METRIC_FIELD_UNITS: dict[str, str] = {
    "avg_zone_temp": "degC",
    "min_zone_temp": "degC",
    "max_zone_temp": "degC",
    "fan_runtime_hours": "h",
    "fault_hours": "h",
    "comfort_pct": "%",
}

METRIC_ABS_TOL: dict[str, float] = {"comfort_pct": 0.08, "fault_hours": 0.09}

METRIC_PRIMARY_KEY: dict[str, str] = {
    "AVG-ZONE-TEMP": "avg_zone_temp",
    "FAN-RUNTIME-HOURS": "fan_runtime_hours",
    "FAULT-ELAPSED-HOURS": "fault_hours",
    "UTIL-INTERVAL": "fault_hours",
    "UTIL-MONTHLY": "fault_hours",
    "ZONE-COMFORT-PCT": "comfort_pct",
}

METRIC_KEYS: dict[str, tuple[str, ...]] = {
    "AVG-ZONE-TEMP": ("avg_zone_temp", "min_zone_temp", "max_zone_temp"),
    "FAN-RUNTIME-HOURS": ("fan_runtime_hours",),
    "FAULT-ELAPSED-HOURS": ("fault_hours",),
    "UTIL-INTERVAL": ("fault_hours",),
    "UTIL-MONTHLY": ("fault_hours",),
    "ZONE-COMFORT-PCT": ("comfort_pct",),
}

_PAN_KEYS: dict[str, tuple[str, ...]] = {
    "AVG-ZONE-TEMP": ("avg_zone_temp", "min_zone_temp", "max_zone_temp"),
    "FAN-RUNTIME-HOURS": ("fan_runtime_hours",),
    "FAULT-ELAPSED-HOURS": ("fault_hours",),
    "UTIL-INTERVAL": ("fault_hours",),
    "UTIL-MONTHLY": ("fault_hours",),
    "ZONE-COMFORT-PCT": ("comfort_pct",),
}


def build_metric_detail(
    rule_id: str,
    sql_rows: list[dict] | None,
    pan: dict[str, dict[str, Any]],
    df_rows: list[dict] | None,
) -> dict[str, list[dict[str, Any]]]:
    """Per equipment: compared metric fields with pandas, SQL, and optional DataFusion values."""
    keys = METRIC_KEYS[rule_id]
    pan_keys = _PAN_KEYS[rule_id]
    sql_by = {str(r["equipment_id"]): r for r in (sql_rows or []) if r.get("equipment_id") is not None}
    df_by = {str(r["equipment_id"]): r for r in (df_rows or []) if r.get("equipment_id") is not None}
    out: dict[str, list[dict[str, Any]]] = {}
    for eid in sorted(set(sql_by) | set(pan) | set(df_by)):
        prow, srow, drow = pan.get(eid, {}), sql_by.get(eid, {}), df_by.get(eid, {})
        fields: list[dict[str, Any]] = []
        for sk, pk in zip(keys, pan_keys, strict=True):
            fields.append(
                {
                    "key": sk,
                    "unit": METRIC_FIELD_UNITS.get(sk, ""),
                    "pandas": prow.get(pk),
                    "sql": srow.get(sk),
                    "datafusion": drow.get(sk) if df_rows is not None else None,
                }
            )
        out[eid] = fields
    return out
