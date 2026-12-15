"""OAT-METEO point binding (#1949): compare each physical outdoor-air sensor once per bound point_id."""

from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from open_fdd.rules.base import hours_true, RuleResult
from open_fdd.rules import RULES_BY_ID
from open_fdd.rules.runner import merge_weather, run_cookbook_rule

OAT_ROLE = "outdoor_air_intake_temperature"
OAT_ALIASES = (OAT_ROLE, "oa_t", "outside_air_temperature")
WEB_ROLE = "weather_service_air_temperature"


def _bindings(input_point: list[dict] | None, equipment_ids: list[str]) -> dict[str, str]:
    """equipment_id -> point_id for outdoor_air_intake_temperature."""
    out: dict[str, str] = {}
    for row in input_point or []:
        if row.get("role") != OAT_ROLE:
            continue
        eid = row.get("equipment_id")
        pid = row.get("point_id")
        if eid and pid:
            out[str(eid)] = str(pid)
    for eid in equipment_ids:
        out.setdefault(eid, eid)
    return out


def _share_counts(input_point: list[dict] | None, bindings: dict[str, str]) -> dict[str, int]:
    """Distinct equipment_id per point_id (input_point when present)."""
    counts: dict[str, set[str]] = {}
    for row in input_point or []:
        if row.get("role") != OAT_ROLE:
            continue
        pid, eid = row.get("point_id"), row.get("equipment_id")
        if pid and eid:
            counts.setdefault(str(pid), set()).add(str(eid))
    if counts:
        return {pid: len(eqs) for pid, eqs in counts.items()}
    flat: dict[str, int] = {}
    for pid in bindings.values():
        flat[pid] = flat.get(pid, 0) + 1
    return flat


def _bas_series(df: pd.DataFrame) -> pd.Series | None:
    for col in OAT_ALIASES:
        if col in df.columns:
            s = pd.to_numeric(df[col], errors="coerce")
            if s.notna().any():
                return s
    return None


def _oat_series(df: pd.DataFrame) -> pd.Series | None:
    """Outdoor-air column per row, including NULL samples (parity with SQL point_readings)."""
    for col in OAT_ALIASES:
        if col in df.columns:
            return pd.to_numeric(df[col], errors="coerce")
    return None


def _reference_equipment(bindings: dict[str, str], frames: Mapping[str, pd.DataFrame], point_id: str) -> str | None:
    """Binder with the most history rows for ``point_id`` (tie: lexicographic equipment_id)."""
    counts: list[tuple[int, str]] = []
    for eid, pid in bindings.items():
        if pid != point_id or eid not in frames:
            continue
        counts.append((len(frames[eid]), eid))
    if not counts:
        return None
    counts.sort(key=lambda x: (-x[0], x[1]))
    return counts[0][1]


def point_frame_for_oat(
    frames: Mapping[str, pd.DataFrame],
    bindings: dict[str, str],
    point_id: str,
    *,
    weather: pd.DataFrame | None = None,
    n_equip: int = 1,
) -> pd.DataFrame | None:
    """One UTC-indexed frame for ``point_id``: merged timestamps from every bound equipment, OAT from each row."""
    oat_parts: list[pd.Series] = []
    own_web_parts: list[pd.Series] = []
    index_parts: list[pd.Index] = []
    ref_eid = _reference_equipment(bindings, frames, point_id) if n_equip > 1 else None
    ref_index: pd.Index | None = frames[ref_eid].index if ref_eid else None
    for eid, pid in sorted(bindings.items()):
        if pid != point_id or eid not in frames:
            continue
        df = frames[eid]
        index_parts.append(df.index)
        oat = _oat_series(df)
        if oat is not None:
            oat_parts.append(oat)
        if n_equip <= 1 and WEB_ROLE in df.columns:
            own_web_parts.append(pd.to_numeric(df[WEB_ROLE], errors="coerce"))
    if not oat_parts or not index_parts:
        return None
    combined = pd.concat(oat_parts, axis=1)
    oa = combined.max(axis=1, skipna=True)
    if n_equip > 1:
        n_reporting = pd.concat(
            [pd.Series(1, index=s.index, dtype="float64") for s in oat_parts], axis=1,
        ).sum(axis=1, min_count=0)
        on_ref = oa.index.isin(ref_index) if ref_index is not None else pd.Series(False, index=oa.index)
        keep = oa.notna() | (n_reporting > 1) | (oa.isna() & on_ref)
        oa = oa[keep]
        if oa.empty:
            return None
    else:
        full_index = index_parts[0]
        for idx in index_parts[1:]:
            full_index = full_index.union(idx)
        oa = oa.reindex(full_index.sort_values())
        if oa.notna().sum() == 0:
            return None
    out = pd.DataFrame({OAT_ROLE: oa})
    if n_equip <= 1 and own_web_parts:
        out[WEB_ROLE] = pd.concat(own_web_parts, axis=1).max(axis=1)
    out = merge_weather(out, weather)
    return out


def _oat_compare_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Columns the OAT-METEO runner expects for BAS-vs-web availability checks."""
    out = df.copy()
    bas = _bas_series(out)
    if bas is not None and "bas-outside-air-temp" not in out.columns:
        out["bas-outside-air-temp"] = bas
    return out


def run_oat_meteo_on_point(
    point_df: pd.DataFrame,
    *,
    equipment_id: str,
    point_id: str,
    shared: bool,
    poll_seconds: float,
    params: dict[str, Any],
) -> RuleResult:
    rule = RULES_BY_ID["OAT-METEO"]
    res = run_cookbook_rule(
        rule,
        _oat_compare_frame(point_df),
        equipment_id=equipment_id,
        equipment_kind="ahu",
        poll_seconds=poll_seconds,
        params_by_rule={rule.id: params},
        weather=None,
        skip_weather_merge=True,
        require_operational_gates=True,
        apply_quality=False,
    )
    res.metrics["subject_point_id"] = point_id
    res.metrics["shared_point"] = bool(shared)
    return res


def run_oat_meteo_with_bindings(
    frames: Mapping[str, pd.DataFrame],
    *,
    input_point: list[dict] | None,
    poll_seconds: float,
    params: dict[str, Any] | None = None,
    weather: pd.DataFrame | None = None,
) -> dict[str, tuple[float | None, str, Any]]:
    """Run OAT-METEO for every equipment using point-level compare (SQL parity for #1949)."""
    equips = list(frames)
    bindings = _bindings(input_point, equips)
    shares = _share_counts(input_point, bindings)
    params = dict(params or {})
    merged = {e: frames[e].copy() for e in equips}
    out: dict[str, tuple[float | None, str, Any]] = {}
    rule = RULES_BY_ID["OAT-METEO"]
    for eid in equips:
        pid = bindings[eid]
        n_equip = shares.get(pid, 1)
        pf = point_frame_for_oat(merged, bindings, pid, weather=weather, n_equip=n_equip)
        if pf is None or pf.empty:
            out[eid] = (None, "SKIPPED_MISSING_ROLES", None)
            continue
        res = run_oat_meteo_on_point(
            pf,
            equipment_id=eid,
            point_id=pid,
            shared=n_equip > 1,
            poll_seconds=poll_seconds,
            params={**params, "confirm_min": params.get("confirm_min", rule.confirm_seconds / 60.0)},
        )
        ph = None
        if res.status == "PASS":
            ph = 0.0
        elif res.confirmed_fault is not None and res.status == "FAULT":
            ph = hours_true(res.confirmed_fault, poll_seconds)
        elif res.fault_hours is not None:
            ph = float(res.fault_hours)
        out[eid] = (ph, str(res.status), res)
    return out
