"""Readable inline pandas twins for RDF analytics pilots (visible equations)."""
from __future__ import annotations

from typing import Any

import pandas as pd

from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS

GAP_MS = int(round(ELAPSED_MAX_GAP_SECONDS * 1000.0))
ON_THRESH = 0.05


def _on_fraction(series: pd.Series) -> pd.Series:
    v = series.astype(float)
    norm = v.where(v <= 1.5, v / 100.0)
    return (norm > ON_THRESH).astype(int)


def economizer_fan_on_h_pandas(fan: pd.Series, *, max_gap_ms: int = GAP_MS) -> float:
    """Fan run hours on fan observation times only (NaN = context-only, not an off sample)."""
    obs = fan.dropna()
    if obs.empty:
        return 0.0
    ts = obs.index.as_unit("ms").asi8
    fan_on = _on_fraction(obs.astype(float))
    dt = pd.Series(ts, index=obs.index).diff().shift(-1)
    on_ms = (fan_on * dt).where((dt > 0) & (dt <= max_gap_ms), 0).sum()
    return float(on_ms) / 3_600_000.0


def economizer_design_context_pandas(
    frames: dict[str, pd.DataFrame],
    roles: list[tuple[str, str, str]],
    design: dict[str, dict[str, Any]],
    validation: dict[str, dict[str, Any]],
    *,
    max_gap_ms: int = GAP_MS,
) -> list[dict[str, Any]]:
    """fan_on_h = sum(dt_ms where fan on) / 3.6e6; enrich with RDF design params."""
    fan_eq = {eq for eq, tag, _k in roles if tag == "fan"}
    out: list[dict[str, Any]] = []
    for equipment_id, frame in frames.items():
        if equipment_id not in fan_eq or "fan" not in frame.columns:
            continue
        fan_on_h = economizer_fan_on_h_pandas(frame["fan"], max_gap_ms=max_gap_ms)
        drow = design.get(equipment_id, {})
        vrow = validation.get(equipment_id, {})
        out.append(
            {
                "equipment_id": equipment_id,
                "fan_on_h": fan_on_h,
                "design_supply_airflow_lps": drow.get("design_supply_airflow"),
                "min_oa_fraction": drow.get("min_oa_fraction"),
                "economizer_type": drow.get("economizer_type"),
                "assessment_status": vrow.get("assessment_status", "NOT_ASSESSED"),
                "reason_code": vrow.get("reason_code"),
            }
        )
    return sorted(out, key=lambda r: r["equipment_id"])


def run_hours_per_rated_kw_pandas(
    series: pd.Series,
    *,
    rated_kw: float | None,
    max_gap_ms: int = GAP_MS,
) -> dict[str, float | None]:
    ts = series.index.as_unit("ms").asi8
    on = _on_fraction(series.astype(float))
    dt = pd.Series(ts, index=series.index).diff().shift(-1)
    run_ms = (on * dt).where((dt > 0) & (dt <= max_gap_ms), 0).sum()
    run_hours = float(run_ms) / 3_600_000.0
    ratio = run_hours / rated_kw if rated_kw and rated_kw > 0 else None
    return {"run_hours": run_hours, "motor_rated_power_kw": rated_kw, "run_hours_per_kw": ratio}


def mech_cooling_pct_rated_pandas(
    series: pd.Series,
    *,
    rated_kw: float | None,
    max_gap_ms: int = GAP_MS,
) -> dict[str, float | None]:
    ts = series.index.as_unit("ms").asi8
    on = _on_fraction(series.astype(float))
    dt = pd.Series(ts, index=series.index).diff().shift(-1)
    on_ms = (on * dt).where((dt > 0) & (dt <= max_gap_ms), 0).sum()
    cooling_on_h = float(on_ms) / 3_600_000.0
    ratio = cooling_on_h / rated_kw if rated_kw and rated_kw > 0 else None
    return {
        "cooling_on_h": cooling_on_h,
        "rated_cooling_capacity_kw": rated_kw,
        "cooling_on_h_per_kw_rated": ratio,
    }


def meter_equipment_rollup_pandas(
    daily: pd.DataFrame,
    edges: list[tuple[str, str]],
    *,
    energy_role: str = "electric_energy",
) -> pd.DataFrame:
    """served_energy_delta(day) = sum meter delta_val for meters feeding equipment."""
    if daily.empty:
        return pd.DataFrame(columns=["equipment_id", "day_ms", "served_energy_delta"])
    if "role" in daily.columns:
        daily = daily[daily["role"] == energy_role]
    edge_map: dict[str, list[str]] = {}
    for meter_id, equip_id in edges:
        edge_map.setdefault(equip_id, [])
        if meter_id not in edge_map[equip_id]:
            edge_map[equip_id].append(meter_id)
    parts = []
    for equip, meters in edge_map.items():
        sub = daily[daily["equipment_id"].isin(meters)]
        if sub.empty:
            continue
        agg = sub.groupby("day_ms", as_index=False)["delta_val"].sum()
        agg["equipment_id"] = equip
        agg = agg.rename(columns={"delta_val": "served_energy_delta"})
        parts.append(agg)
    if not parts:
        return pd.DataFrame(columns=["equipment_id", "day_ms", "served_energy_delta"])
    out = pd.concat(parts, ignore_index=True)
    return out.sort_values(["equipment_id", "day_ms"], ascending=[True, False])
