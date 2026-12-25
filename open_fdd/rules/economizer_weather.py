"""Weather-aware economizer / mechanical-cooling diagnostics.

Shared helpers for ECON-3, MECH-OAT-1, ECON-6, and related analytics.
Strict web-weather only — never silently substitute BAS OAT/RH.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from open_fdd.rules.cookbook_catalog import _f, _false, as_bool, norm_cmd
from open_fdd.rules.rule_metrics import metrics_out


def resolve_web_drybulb_dewpoint(d: pd.DataFrame) -> tuple[pd.Series | None, pd.Series | None, str]:
    """Return (dry_bulb_c, dewpoint_c, source) from web weather columns only.

    Dewpoint comes from ``web-outside-air-dewpoint`` or is calculated from web DB+RH.
    """
    from open_fdd.analytics.weather_psychrometrics import dewpoint_c_from_db_rh

    if "weather_service_air_temperature" not in d.columns or not d["weather_service_air_temperature"].notna().any():
        return None, None, "missing_web_oat"
    db = pd.to_numeric(d["weather_service_air_temperature"], errors="coerce")
    if "weather_service_air_dew_point_temperature" in d.columns and d["weather_service_air_dew_point_temperature"].notna().any():
        dp = pd.to_numeric(d["weather_service_air_dew_point_temperature"], errors="coerce")
        return db, dp, "web_dewpoint"
    if "weather_service_air_relative_humidity" in d.columns and d["weather_service_air_relative_humidity"].notna().any():
        rh = pd.to_numeric(d["weather_service_air_relative_humidity"], errors="coerce")
        dp = dewpoint_c_from_db_rh(db, rh)
        return db, dp, "web_db_rh_magnus"
    return db, None, "missing_web_dewpoint_and_rh"


def free_cool_opportunity_mask(
    db: pd.Series,
    dp: pd.Series,
    *,
    db_min: float = 15.555556,
    db_max: float = 22.222222,
    dp_max: float = 15.555556,
) -> pd.Series:
    """15.6°C ≤ DB < 22.2°C AND DP < 15.6°C (inclusive low dry-bulb)."""
    return db.notna() & dp.notna() & (db >= db_min) & (db < db_max) & (dp < dp_max)


def mechanical_proof_mask(
    d: pd.DataFrame, p: dict, equipment_type: str = "", equipment_id: str = ""
) -> tuple[pd.Series, str]:
    """Proven DX / chiller mechanical cooling — never cooling-valve-alone."""
    from open_fdd.analytics.core import mech_cooling_run_mask

    run, kind = mech_cooling_run_mask(
        d,
        equipment_type=equipment_type or str(p.get("equipment_type", "")),
        equipment_id=equipment_id or str(p.get("equipment_id", "")),
    )
    if run is None:
        return _false(d.index), ""
    return run.reindex(d.index).fillna(False).astype(bool), kind


def econ3_compute(d: pd.DataFrame, p: dict, poll: float, wx_ok: bool = True) -> pd.Series:
    """Fault: mech cooling while free cooling available but OA damper not integrated-open.

    Weather: strict web dry-bulb + dewpoint (calculated from web RH if needed).
    Band: 15.6 ≤ DB < 22.2°C and DP < 15.6°C. Damper must be ≥ integrated threshold (default 90%).
    """
    del wx_ok  # web presence is resolved explicitly below
    if not {"outdoor_air_intake_damper_position_command", "cooling_valve_position_command"}.issubset(d.columns):
        return _false(d.index)
    db, dp, src = resolve_web_drybulb_dewpoint(d)
    if db is None or dp is None:
        metrics_out(p)["econ3_weather_source"] = src
        return _false(d.index)

    db_min = _f(p, "econ3_db_min", 15.555556)
    db_max = _f(p, "econ3_db_max", 22.222222)
    dp_max = _f(p, "econ3_dp_max", 15.555556)
    damper_hi = _f(p, "econ3_damper_hi", 0.90)
    clg_open = _f(p, "clg_open_min", 0.01)

    econ = norm_cmd(d["outdoor_air_intake_damper_position_command"]).fillna(0)
    clg = norm_cmd(d["cooling_valve_position_command"]).fillna(0)
    opportunity = free_cool_opportunity_mask(db, dp, db_min=db_min, db_max=db_max, dp_max=dp_max)
    mech = clg > clg_open
    not_integrated = econ < damper_hi
    raw = opportunity & mech & not_integrated
    metrics_out(p)["econ3_weather_source"] = src
    return raw.fillna(False)


def econ7_compute(d: pd.DataFrame, p: dict, poll: float) -> pd.Series:
    """Fault: economizer-OK web weather with cooling demand, but OA damper not economizing.

    Economizer OK: web dew point < 15.555556°C AND dry-bulb < 22.222222°C (above a freeze-guard
    floor, default 1.666667°C). Dewpoint comes from the web sensor or is calculated from
    web DB+RH. Cooling demand: cooling valve open OR proven DX/chiller cooling.
    Expected operation: economizer-only below 15.555556°C DB (see MECH-OAT-1) and
    mech + integrated economizer in the 60–22.222222°C band (see ECON-3).
    """
    del poll
    if "outdoor_air_intake_damper_position_command" not in d.columns:
        return _false(d.index)
    db, dp, src = resolve_web_drybulb_dewpoint(d)
    metrics_out(p)["econ7_weather_source"] = src
    if db is None or dp is None:
        return _false(d.index)

    db_min = _f(p, "econ7_db_min", 1.666667)
    db_max = _f(p, "econ7_db_max", 22.222222)
    dp_max = _f(p, "econ7_dp_max", 15.555556)
    damper_min = _f(p, "econ7_damper_min", 0.50)

    econ_ok = free_cool_opportunity_mask(db, dp, db_min=db_min, db_max=db_max, dp_max=dp_max)

    demand = _false(d.index)
    has_demand_signal = False
    if "cooling_valve_position_command" in d.columns and d["cooling_valve_position_command"].notna().any():
        demand = demand | (norm_cmd(d["cooling_valve_position_command"]).fillna(0) > _f(p, "clg_open_min", 0.05))
        has_demand_signal = True
    mech, kind = mechanical_proof_mask(d, p)
    metrics_out(p)["econ7_proof"] = kind
    if kind:
        demand = demand | mech
        has_demand_signal = True
    if not has_demand_signal:
        metrics_out(p)["econ7_skip"] = "missing_cooling_demand_signal"
        return _false(d.index)

    econ = norm_cmd(d["outdoor_air_intake_damper_position_command"]).fillna(0)
    return (econ_ok & demand & (econ < damper_min)).fillna(False)


def mech_oat1_compute(d: pd.DataFrame, p: dict, poll: float) -> pd.Series:
    """Fault: proven mechanical cooling while web dry-bulb < 15.555556°C."""
    del poll
    db, _dp, src = resolve_web_drybulb_dewpoint(d)
    metrics_out(p)["mech_oat1_weather_source"] = src
    if db is None:
        return _false(d.index)
    oat_max = _f(p, "mech_oat_max", 15.555556)
    run, kind = mechanical_proof_mask(d, p)
    metrics_out(p)["mech_oat1_proof"] = kind
    if not kind:
        return _false(d.index)
    return (db.notna() & (db < oat_max) & run).fillna(False)


HW_PROOF_ROLES = ("pump_operating_status", "supply_hot_water_temperature")


def hw_oat1_compute(d: pd.DataFrame, p: dict, poll: float) -> pd.Series:
    """Fault (#1782, twin of hw_oat_1.sql): hot-water plant proven on while web dry-bulb > hw_oat_min (18.3 °C).

    Proven on per sample: hot-water pump status > 0.05, or hot-water supply temperature > hw_on_min (43.3 °C). The gate
    is the web dry bulb at each sample, never a daily maximum. Missing web OAT or proof: the runner skips the rule.
    """
    del poll
    db, _dp, src = resolve_web_drybulb_dewpoint(d)
    metrics_out(p)["hw_oat1_weather_source"] = "web_dry_bulb" if db is not None else src
    if db is None:
        return _false(d.index)
    on = _false(d.index)
    kinds = []
    for role, thr in (("pump_operating_status", 0.05), ("supply_hot_water_temperature", _f(p, "hw_on_min", 43.333333))):
        if role in d.columns and d[role].notna().any():
            on = on | (pd.to_numeric(d[role], errors="coerce") > thr)
            kinds.append(role)
    metrics_out(p)["hw_oat1_proof"] = "+".join(kinds)
    return (db.notna() & (db > _f(p, "hw_oat_min", 18.333333)) & on).fillna(False)


def econ6_compute(d: pd.DataFrame, p: dict, poll: float) -> pd.Series:
    """Fault: OA damper above winter min-OA ceiling while web OAT < −3.888889°C."""
    del poll
    if "outdoor_air_intake_damper_position_command" not in d.columns:
        return _false(d.index)
    db, _dp, src = resolve_web_drybulb_dewpoint(d)
    metrics_out(p)["econ6_weather_source"] = src
    if db is None:
        return _false(d.index)
    oat_max = _f(p, "econ6_oat_max", -3.888889)
    damper_max = _f(p, "econ6_damper_max", 0.25)
    econ = norm_cmd(d["outdoor_air_intake_damper_position_command"]).fillna(0)
    return (db.notna() & (db < oat_max) & (econ > damper_max)).fillna(False)


CHW_NOLOAD_PROOF_ROLES: tuple[tuple[str, float], ...] = (
    ("chiller_operating_status", 0.05),
    ("chiller_command", 0.05),
    ("chilled_water_pump_operating_status", 0.05),
    ("chilled_water_pump_command", 0.05),
)


def chw_noload_run_mask(d: pd.DataFrame) -> tuple[pd.Series, str]:
    """Running proof twin of ``chw_noload_1.sql`` (chiller or pump status/command above 0.05)."""
    cols: list[tuple[str, pd.Series]] = []
    for role, _thr in CHW_NOLOAD_PROOF_ROLES:
        if role not in d.columns:
            continue
        v = pd.to_numeric(d[role], errors="coerce")
        if not v.notna().any():
            continue
        cols.append((role, v))
    if not cols:
        return _false(d.index), ""

    stacked = pd.concat([v for _, v in cols], axis=1)
    any_present = stacked.notna().any(axis=1)
    any_on = (stacked.fillna(0) > 0.05).any(axis=1)
    running = any_on & any_present
    kinds = "+".join(role for role, _ in cols)
    return running.fillna(False).astype(bool), kinds


def chw_noload_load_sat(d: pd.DataFrame) -> pd.Series | None:
    """``COALESCE(zone_load_satisfied_status, air_handling_unit_load_satisfied_status)`` as 0/1."""
    z_col, a_col = "zone_load_satisfied_status", "air_handling_unit_load_satisfied_status"
    has_zone = z_col in d.columns and d[z_col].notna().any()
    has_ahu = a_col in d.columns and d[a_col].notna().any()
    if not has_zone and not has_ahu:
        return None
    zone = pd.to_numeric(d[z_col], errors="coerce") if has_zone else None
    ahu = pd.to_numeric(d[a_col], errors="coerce") if has_ahu else None
    if zone is not None and ahu is not None:
        return zone.combine_first(ahu)
    if zone is not None:
        return zone
    return ahu


def chw_noload1_compute(d: pd.DataFrame, p: dict, poll: float) -> pd.Series:
    """Fault: chiller or pump proven running while building load is satisfied.

    Run proof matches ``chw_noload_1.sql``. Satisfaction uses zone when bound, else AHU
    (``load_satisfaction`` enrichment before batch run).
    """
    del poll
    run, kind = chw_noload_run_mask(d)
    metrics_out(p)["chw_noload_proof"] = kind
    if not kind:
        return _false(d.index)

    load_sat = chw_noload_load_sat(d)
    if load_sat is None:
        metrics_out(p)["chw_noload_skip"] = "missing_load_satisfaction"
        return _false(d.index)

    satisfied = load_sat > 0.5
    return (run & satisfied).fillna(False)


def web_weather_missing_reasons(df: pd.DataFrame) -> list[str]:
    """Roles missing for strict web dry-bulb + dewpoint/RH resolution."""
    if "weather_service_air_temperature" not in df.columns or not df["weather_service_air_temperature"].notna().any():
        return ["weather_service_air_temperature"]
    has_dp = "weather_service_air_dew_point_temperature" in df.columns and df["weather_service_air_dew_point_temperature"].notna().any()
    has_rh = "weather_service_air_relative_humidity" in df.columns and df["weather_service_air_relative_humidity"].notna().any()
    if not has_dp and not has_rh:
        return ["web-outside-air-dewpoint|web-outside-air-humidity"]
    return []
