"""OAT-METEO point binding (#1949): compare each physical outdoor-air sensor once per bound point_id."""

from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from open_fdd.rules.base import hours_true, RuleResult
from open_fdd.rules import cookbook_catalog as cb
from open_fdd.rules import RULES_BY_ID
from open_fdd.rules.runner import WEB_OAT_OWN_COL, WEB_OAT_SITE_AGE_COL, WEB_OAT_SITE_COL, merge_weather, run_cookbook_rule


def _bindings(input_point: list[dict] | None, equipment_ids: list[str]) -> dict[str, str]:
    """equipment_id -> point_id for outdoor_air_intake_temperature."""
    out: dict[str, str] = {}
    for row in input_point or []:
        if row.get("role") != "outdoor_air_intake_temperature":
            continue
        eid = row.get("equipment_id")
        pid = row.get("point_id")
        if eid and pid:
            out[str(eid)] = str(pid)
    for eid in equipment_ids:
        out.setdefault(eid, eid)
    return out


def _share_counts(input_point: list[dict] | None, bindings: dict[str, str]) -> dict[str, int]:
    """Site-wide oat bindings (input_point), not the per-equipment frames list (#1949 / NF plugin)."""
    counts: dict[str, int] = {}
    for row in input_point or []:
        if row.get("role") != "outdoor_air_intake_temperature":
            continue
        pid = row.get("point_id")
        if pid:
            counts[str(pid)] = counts.get(str(pid), 0) + 1
    if counts:
        return counts
    for pid in bindings.values():
        counts[pid] = counts.get(pid, 0) + 1
    return counts


def point_frame_for_oat(
    frames: Mapping[str, pd.DataFrame],
    bindings: dict[str, str],
    point_id: str,
) -> pd.DataFrame | None:
    """One UTC-indexed frame for ``point_id``: merged timestamps from every bound equipment, OAT from each row."""
    parts: list[pd.DataFrame] = []
    role = "outdoor_air_intake_temperature"
    web_role = "weather_service_air_temperature"
    for eid, pid in bindings.items():
        if pid != point_id or eid not in frames:
            continue
        df = frames[eid]
        use = pd.DataFrame(index=df.index)
        if role in df.columns:
            use[role] = df[role]
        if web_role in df.columns:
            use[web_role] = df[web_role]
        for col in (WEB_OAT_OWN_COL, WEB_OAT_SITE_COL, WEB_OAT_SITE_AGE_COL):
            if col in df.columns:
                use[col] = df[col]
        parts.append(use)
    if not parts:
        return None
    merged = pd.concat(parts).sort_index(kind="stable")
    merged = merged[~merged.index.duplicated(keep="last")]
    return merged


def _oat_compare_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Columns the OAT-METEO runner expects for BAS-vs-web availability checks."""
    out = df.copy()
    if "outdoor_air_intake_temperature" in out.columns and "bas-outside-air-temp" not in out.columns:
        out["bas-outside-air-temp"] = out["outdoor_air_intake_temperature"]
    out.attrs["has_bas_oat"] = True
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
    merged = {e: merge_weather(frames[e].copy(), weather) for e in equips}
    out: dict[str, tuple[float | None, str, Any]] = {}
    rule = RULES_BY_ID["OAT-METEO"]
    for eid in equips:
        pid = bindings[eid]
        pf = point_frame_for_oat(merged, bindings, pid)
        if pf is None or pf.empty:
            out[eid] = (None, "SKIPPED_MISSING_ROLES", None)
            continue
        res = run_oat_meteo_on_point(
            pf,
            equipment_id=eid,
            point_id=pid,
            shared=shares.get(pid, 1) > 1,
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
