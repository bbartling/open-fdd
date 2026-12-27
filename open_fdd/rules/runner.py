"""Run the 50-rule pandas cookbook with explicit skip / not-applicable behavior."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import pandas as pd

from open_fdd.rules import cookbook_catalog as cb
from open_fdd.rules.base import (
    RuleResult,
    _eligible_hold_seconds,
    confirm_fault,
    equipment_off,
    error_result,
    finalize_result,
    hours_true,
    not_applicable,
    params_fingerprint,
    skipped,
    skipped_no_run_proof,
)
from open_fdd.rules.operational_gate import RULE_GATES, resolve_operational_mask, should_skip_equipment_off
from open_fdd.run_proof import run_proof_gate_on, run_proof_gated_ids
from open_fdd.analytics.site_model import normalize_equipment_type, resolve_equipment_type


def infer_equipment_kind(
    equipment_id: str = "",
    *,
    equipment_type: str = "",
    df: pd.DataFrame | None = None,
    role_map: dict | None = None,
) -> str:
    """Map a recognized stamp to a cookbook kind. Equipment-id text is not a kind."""
    t = resolve_equipment_type(
        equipment_id or (str(df.attrs.get("equipment_id", "")) if df is not None else ""),
        df=df,
        role_map=role_map,
        explicit=equipment_type or None,
    )
    return {
        "AHU": "ahu",
        "VAV": "vav",
        "CHW_PLANT": "chiller",
        "CHILLER": "chiller",
        "COOLING_TOWER": "cooling_tower",
        "BOILER": "boiler",
        "HP": "heatpump",
        "WEATHER": "weather",
        "METER": "meter",
        "FCU": "zone_other",
        "ZONE_OTHER": "zone_other",
        "GENERAL": "general",
        "UNKNOWN": "unknown",
    }.get(t, "unknown")


#: #1642: web weather joins the equipment frame as-of, as the SQL rules do: the latest non-null reading at or before the
#: sample, at most WEB_CADENCE_SECONDS + WEB_ASOF_MARGIN_SECONDS (sql/fdd/runtime_defaults.json: 1200 + 300) old.
WEB_ASOF_BOUND_SECONDS = 1500.0


def _utc_ns(idx):
    idx = pd.DatetimeIndex(idx)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    return idx.tz_convert("UTC").as_unit("ns").asi8


def _weather_asof(wx: pd.DataFrame, index: pd.Index, bound_seconds: float = WEB_ASOF_BOUND_SECONDS) -> pd.DataFrame:
    """Each weather column joined as-of to ``index`` (rows keep their order; duplicates and NaT are allowed)."""
    import numpy as np

    out = pd.DataFrame(index=index)
    if not isinstance(index, pd.DatetimeIndex) or not isinstance(wx.index, pd.DatetimeIndex) or len(index) == 0:
        return wx.reindex(index)

    t = _utc_ns(index)
    bound = np.int64(round(float(bound_seconds) * 1e9))
    for col in wx.columns:
        s = wx[col].dropna()
        if s.empty:
            out[col] = pd.Series(np.nan, index=index, dtype=float) if wx[col].dtype.kind in "fiu" else None
            continue
        s = s[~s.index.duplicated(keep="last")].sort_index()
        ts = _utc_ns(s.index)
        pos = np.searchsorted(ts, t, side="right") - 1
        ok = (pos >= 0) & (t - ts[np.clip(pos, 0, None)] <= bound)
        vals = s.to_numpy()[np.clip(pos, 0, None)]
        col_out = pd.Series(vals, index=index, dtype=s.dtype if s.dtype.kind in "fiub" else object)
        out[col] = col_out.where(ok)
    return out


def _asof_value_age(s: pd.Series, index: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series]:
    """The latest non-null reading of ``s`` at or before each ``index`` time, with its age in seconds (NaN when none), unbounded."""
    import numpy as np

    s = pd.to_numeric(s, errors="coerce").dropna()
    nan = pd.Series(np.nan, index=index, dtype=float)
    if s.empty or len(index) == 0:
        return nan, nan.copy()
    s = s[~s.index.duplicated(keep="last")].sort_index()
    ts = _utc_ns(s.index)
    t = _utc_ns(index)
    pos = np.searchsorted(ts, t, side="right") - 1
    ok = pos >= 0
    safe = np.clip(pos, 0, None)
    vals = pd.Series(s.to_numpy(dtype=float)[safe], index=index).where(ok)
    age = pd.Series((t - ts[safe]) / 1e9, index=index).where(ok)
    return vals, age


#: #1950: the explicit OAT-METEO inputs ``merge_weather`` adds, as columns (a ``DataFrame.attrs`` entry is lost by concat / merge):
#: the equipment's own web OAT before the site weather fills it, the site weather's latest reading at or before the sample and
#: that reading's age in seconds. The rule applies its tuned cadence + margin to the age.
WEB_OAT_OWN_COL = "web_oat_own"
WEB_OAT_SITE_COL = "web_oat_site"
WEB_OAT_SITE_AGE_COL = "web_oat_site_age_s"
_WEB_OAT_ROLE = "weather_service_air_temperature"


@lru_cache(maxsize=1)
def _weather_role_names() -> frozenset[str]:
    """The weather roles: those the roles contract scopes to the site weather (``haystack.binding_scope == "weather"``)."""
    from open_fdd.point_roles import roles

    return frozenset(name for name, rec in roles().items() if (rec.get("haystack") or {}).get("binding_scope") == "weather")


def merge_weather(df: pd.DataFrame, weather: pd.DataFrame | None) -> pd.DataFrame:
    """Align/enrich web weather onto an equipment frame, then resolve effective OAT.

    Adds ``oa_t_effective`` / ``oa_t_effective_source`` / optional ``bas_oa_t`` before
    missing-role checks. Never overwrites a real BAS ``outdoor_air_intake_temperature`` column.
    """
    from open_fdd.analytics.weather_psychrometrics import dewpoint_c_from_db_rh, enrich_weather_frame, wetbulb_c_stull
    from open_fdd.analytics.weather_resolver import apply_effective_oat_columns

    import numpy as np

    out = df.copy()
    if weather is not None and not weather.empty:
        wx_full = enrich_weather_frame(weather)
        if _WEB_OAT_ROLE in wx_full.columns and isinstance(out.index, pd.DatetimeIndex) and isinstance(wx_full.index, pd.DatetimeIndex):
            # #1936/#1950: the equipment's own web OAT (all NaN when it has none) before the site weather fills the column, and the site
            # reading with its age, as columns the OAT-METEO rule reads with its tuned bound
            out[WEB_OAT_OWN_COL] = (pd.to_numeric(out[_WEB_OAT_ROLE], errors="coerce") if _WEB_OAT_ROLE in out.columns
                                    else pd.Series(float("nan"), index=out.index))
            out[WEB_OAT_SITE_COL], out[WEB_OAT_SITE_AGE_COL] = _asof_value_age(wx_full[_WEB_OAT_ROLE], out.index)
        wx = _weather_asof(wx_full, out.index)   # #1642: as-of, as SQL (an exact match is always within the bound)
        roles = _weather_role_names()
        own_oat = (pd.to_numeric(out[_WEB_OAT_ROLE], errors="coerce") if _WEB_OAT_ROLE in out.columns
                   else pd.Series(float("nan"), index=out.index))
        use_own = own_oat.notna()   # #1952: one weather source per sample (equipment row when dry-bulb is bound, else the site as-of row)
        for col in wx.columns:
            if col not in out.columns:
                if col in roles:
                    blank = pd.Series(np.nan, index=out.index, dtype=float)
                    out[col] = blank.where(use_own, wx[col])
                else:
                    out[col] = wx[col]
            elif col.startswith("wx_") and out[col].notna().sum() == 0:
                out[col] = wx[col]
            elif col in roles:
                own = pd.to_numeric(out[col], errors="coerce") if out[col].dtype.kind in "fiu" else out[col]
                out[col] = own.where(use_own, wx[col])
    # Derive dewpoint / wet-bulb on the equipment frame when RH landed
    if ("weather_service_air_dew_point_temperature" not in out.columns or out["weather_service_air_dew_point_temperature"].notna().sum() == 0) and {
        "weather_service_air_temperature",
        "weather_service_air_relative_humidity",
    }.issubset(out.columns):
        out["weather_service_air_dew_point_temperature"] = dewpoint_c_from_db_rh(out["weather_service_air_temperature"], out["weather_service_air_relative_humidity"])
    if ("weather_service_air_wet_bulb_temperature" not in out.columns or out["weather_service_air_wet_bulb_temperature"].notna().sum() == 0) and {
        "weather_service_air_temperature",
        "weather_service_air_relative_humidity",
    }.issubset(out.columns):
        out["weather_service_air_wet_bulb_temperature"] = wetbulb_c_stull(out["weather_service_air_temperature"], out["weather_service_air_relative_humidity"])
    return apply_effective_oat_columns(out)


def weather_available(df: pd.DataFrame) -> bool:
    """True when web weather can support free-cool (dewpoint present or derivable)."""
    if "weather_service_air_dew_point_temperature" in df.columns and df["weather_service_air_dew_point_temperature"].notna().any():
        return True
    if "weather_service_air_temperature" in df.columns and "weather_service_air_relative_humidity" in df.columns:
        return df["weather_service_air_temperature"].notna().any() and df["weather_service_air_relative_humidity"].notna().any()
    return False


def econ3_compute(d: pd.DataFrame, p: dict, poll: float, wx_ok: bool = True) -> pd.Series:
    """Mech cooling while free cooling available without integrated OA damper (web weather)."""
    from open_fdd.rules.economizer_weather import econ3_compute as _econ3

    return _econ3(d, p, poll, wx_ok=wx_ok)


def _confirm_seconds(rule: cb.CookbookRule, params: dict) -> float:
    if "confirm_min" in params:
        return float(params["confirm_min"]) * 60.0
    return rule.confirm_seconds


def _missing_roles(rule: cb.CookbookRule, df: pd.DataFrame) -> list[str]:
    """The roles a rule needs that the frame does not carry. A supply-fan-gated rule (``cb.FAN_STATE_RULES``) also needs the fan
    state: with neither the status nor the command bound it is not assessed, never assumed on (#1916; the SQL skip row)."""
    missing = _missing_rule_roles(rule, df)
    if rule.id in cb.FAN_STATE_RULES:
        if not cb.fan_state_bound(df):
            return [r for r in missing if r != "supply_fan_command"] + ["supply_fan_operating_status|supply_fan_command"]
        if rule.id != "FC6":    # a fan with only its status bound is a known state; FC6 also reads the command itself
            missing = [r for r in missing if r != "supply_fan_command"]
    return missing


def _missing_rule_roles(rule: cb.CookbookRule, df: pd.DataFrame) -> list[str]:
    from open_fdd.analytics.weather_resolver import oat_meteo_availability

    if rule.id == "FCU-SENSOR-NULL":
        missing = []
        if "zone_air_temperature_setpoint" not in df.columns or not df["zone_air_temperature_setpoint"].notna().any():
            missing.append("zone_air_temperature_setpoint")
        return missing
    if rule.id == "OAT-METEO":
        ok, reasons = oat_meteo_availability(df)
        return [] if ok else reasons
    if rule.id == "ECON-3":
        from open_fdd.rules.economizer_weather import web_weather_missing_reasons

        missing_wx = web_weather_missing_reasons(df)
        base = []
        for role in ("outdoor_air_intake_damper_position_command", "cooling_valve_position_command"):
            if role not in df.columns or df[role].notna().sum() == 0:
                base.append(role)
        return base + missing_wx
    if rule.id == "ECON-7":
        from open_fdd.rules.economizer_weather import mechanical_proof_mask, web_weather_missing_reasons

        missing_wx = web_weather_missing_reasons(df)
        base = []
        if "outdoor_air_intake_damper_position_command" not in df.columns or df["outdoor_air_intake_damper_position_command"].notna().sum() == 0:
            base.append("outdoor_air_intake_damper_position_command")
        has_demand = "cooling_valve_position_command" in df.columns and df["cooling_valve_position_command"].notna().any()
        if not has_demand:
            _, kind = mechanical_proof_mask(
                df,
                {
                    "equipment_type": str(df.attrs.get("equipment_type", "")),
                    "equipment_id": str(df.attrs.get("equipment_id", "")),
                },
            )
            has_demand = bool(kind)
        if not has_demand:
            base.append("cooling-valve|dx_or_chiller_proof")
        return base + missing_wx
    if rule.id in {"MECH-OAT-1", "ECON-6", "HW-OAT-1"}:
        if "weather_service_air_temperature" not in df.columns or not df["weather_service_air_temperature"].notna().any():
            return ["weather_service_air_temperature"]
        if rule.id == "ECON-6":
            if "outdoor_air_intake_damper_position_command" not in df.columns or not df["outdoor_air_intake_damper_position_command"].notna().any():
                return ["outdoor_air_intake_damper_position_command"]
        if rule.id == "HW-OAT-1":
            # #1782: no hot-water pump status and no supply temperature -> no proof (SQL assessment no_proof)
            from open_fdd.rules.economizer_weather import HW_PROOF_ROLES

            if not any(r in df.columns and df[r].notna().any() for r in HW_PROOF_ROLES):
                return ["pump_operating_status|supply_hot_water_temperature"]
        return []
    if rule.id == "CHW-NOLOAD-1":
        from open_fdd.analytics.load_satisfaction import AHU_SAT_COL, ZONE_SAT_COL
        from open_fdd.rules.economizer_weather import CHW_NOLOAD_PROOF_ROLES

        if not any(r in df.columns and df[r].notna().any() for r, _ in CHW_NOLOAD_PROOF_ROLES):
            return ["chiller_or_pump_proof"]
        has_zone = ZONE_SAT_COL in df.columns and df[ZONE_SAT_COL].notna().any()
        has_ahu = AHU_SAT_COL in df.columns and df[AHU_SAT_COL].notna().any()
        if not has_zone and not has_ahu:
            return ["building-zone-load-satisfied|building-ahu-load-satisfied"]
        return []
    if rule.id == "SCHED-247":
        # #1670: the same ranked proof roles as the SQL rule; pressure is never proof for always-on.
        proofs = cb.SCHED247_STATUS_ROLES + cb.SCHED247_COMMAND_ROLES
        if any(r in df.columns and df[r].notna().any() for r in proofs):
            return []
        return ["fan_or_pump_status_or_cmd"]
    if rule.id == "SCHED-MOTOR-OFFHRS":
        # the ranked run-proof list of sql/fdd/run_proof.json, the occupancy schedule and the hook's site zone fraction
        def has_col(r):
            return r in df.columns and df[r].notna().any()

        missing = [r for r in ("occupancy_status", "zone_satisfied_fraction") if not has_col(r)]
        if not any(has_col(r) for r in cb.SCHED_MOTOR_STATUS_ROLES + cb.SCHED_MOTOR_COMMAND_ROLES):
            missing.append("motor_status_or_cmd")
        return missing
    if rule.id == "FILTER-LOAD":
        # #1783: a filter DP, or fan power and airflow together (SQL assessment 'no_filter_inputs')
        def has(r):
            return r in df.columns and df[r].notna().any()

        if has("filter_air_pressure_delta") or (has("supply_fan_electric_power") and has("discharge_air_volume_flow_rate")):
            return []
        return ["filter_air_pressure_delta|supply_fan_electric_power+discharge_air_volume_flow_rate"]
    if rule.sensor_sweep:
        present = [r for r in cb.SWEEP_SENSOR_ROLES if r in df.columns and df[r].notna().any()]
        return [] if present else ["any sensor role from sweep list"]
    if rule.control_output_sweep:
        from open_fdd.rules.pid_hunting import control_outputs_present

        return [] if control_outputs_present(df) else ["any 0-100% control output (valve, damper or fan speed command)"]
    missing = []
    for role in rule.required_roles:
        if role == "outdoor_air_intake_temperature":
            # Physics rules may use oa_t_effective (web primary / BAS fallback)
            if "outdoor_air_intake_temperature" in df.columns and df["outdoor_air_intake_temperature"].notna().any():
                continue
            if "oa_t_effective" in df.columns and df["oa_t_effective"].notna().any():
                continue
            missing.append(role)
            continue
        if role == "weather_service_air_temperature":
            if role not in df.columns or df[role].notna().sum() == 0:
                missing.append(role)
            continue
        if role not in df.columns or df[role].notna().sum() == 0:
            missing.append(role)
    if rule.id in {"CW-OPT-1", "CW-APR-1", "CW-FAN-1"} and (
        "weather_service_air_wet_bulb_temperature" not in df.columns or df["weather_service_air_wet_bulb_temperature"].notna().sum() == 0
    ):
        missing.append("weather_service_air_wet_bulb_temperature")
    if rule.id in {"CW-APR-1", "CW-FAN-1"}:
        fan_ok = any(
            r in df.columns and df[r].notna().any()
            for r in ("cooling_tower_fan_command", "cooling_tower_fan_command", "supply_fan_command")
        )
        if not fan_ok:
            missing.append("cooling_tower_fan_command|cw_fan_cmd|supply_fan_command")
    return missing


_TEMP_PLOT_MARKERS = (
    "temp",
    "temperature",
    "dewpoint",
    "wetbulb",
)
_PRESSURE_PLOT_MARKERS = ("static-pressure", "pressure", "dp", "differential-pressure")
_TEMP_PCT_COMPANIONS = ("outdoor_air_intake_damper_position_command", "cooling_valve_position_command", "heating_valve_position_command", "terminal_unit_heating_valve_position_command")
_PRESSURE_PCT_COMPANIONS = (
    "supply_fan_command",
    "return_fan_command",
    "chilled_water_pump_command",
    "hw-pump-cmd",
    "pump-cmd",
    "cooling_tower_fan_command",
    "cooling_tower_fan_command",
)
_FAN_CMD_ONLY_RULES = frozenset({"FC1", "AHU-DUCTHI", "TRIM-1", "CMD-1", "SCHED-1", "SCHED-247"})
# Motor/fan proof lane on every rule plot: real status first, else 0/1 derived from cmd.
_STATUS_BOOL_ROLES = (
    "supply_fan_operating_status",
    "pump_operating_status",
    "chilled_water_pump_operating_status",
    "hw-pump-status",
    "compressor_operating_status",
    "chiller_operating_status",
)
_STATUS_CMD_FALLBACKS = (
    "supply_fan_command",
    "return_fan_command",
    "chilled_water_pump_command",
    "hw-pump-cmd",
    "pump-cmd",
    "cooling_tower_fan_command",
    "cooling_tower_fan_command",
)
_OAT_PLOT_ROLES = ("outdoor_air_intake_temperature", "weather_service_air_temperature")


def _role_is_temp(role: str) -> bool:
    r = role.lower()
    return any(m in r for m in _TEMP_PLOT_MARKERS) or r.endswith("-temp") or r.endswith("-sp") and "temp" in r


def _role_is_pressure(role: str) -> bool:
    r = role.lower()
    return any(m in r for m in _PRESSURE_PLOT_MARKERS)


def _plot_series_for_rule(rule: cb.CookbookRule, d: pd.DataFrame) -> dict[str, pd.Series]:
    """Attach rule input columns for plotting (unit-separated in the chart layer).

    Temperature-primary plots pair with OA damper + heat/cool valves (not fan %).
    Pressure-primary / FC1 plots pair with fan or pump speeds.
    """
    out: dict[str, pd.Series] = {}
    if rule.control_output_sweep:
        from open_fdd.rules.pid_hunting import iter_control_output_series

        for label, series in iter_control_output_series(d):
            out[label] = series
        return out
    roles = list(rule.required_roles)
    if rule.sensor_sweep:
        roles = [r for r in cb.SWEEP_SENSOR_ROLES if r in d.columns]
    for role in roles:
        if role in d.columns and d[role].notna().any():
            out[role] = d[role]

    has_temp = any(_role_is_temp(r) for r in out)
    has_pressure = any(_role_is_pressure(r) for r in out)
    allow_fan_cmd = rule.id in _FAN_CMD_ONLY_RULES or has_pressure

    if has_temp and not has_pressure:
        if not allow_fan_cmd:
            out.pop("supply_fan_command", None)
            out.pop("return_fan_command", None)
        for c in _TEMP_PCT_COMPANIONS:
            if c in d.columns and d[c].notna().any():
                out[c] = d[c]
    if has_pressure or rule.id in {"FC1", "AHU-DUCTHI", "TRIM-1"}:
        for c in _PRESSURE_PCT_COMPANIONS:
            if c in d.columns and d[c].notna().any():
                out[c] = d[c]
    if rule.id == "SCHED-247":
        for c in cb.SCHED247_STATUS_ROLES + cb.SCHED247_COMMAND_ROLES:
            if c in d.columns and d[c].notna().any():
                out[c] = d[c]
    _attach_motor_status_lane(out, d)
    _attach_dewpoint_line(out, d)
    return out


def _attach_motor_status_lane(out: dict[str, pd.Series], d: pd.DataFrame) -> None:
    """Add one 0/1 motor/fan status lane to every rule plot when a proof signal exists."""
    if not out:
        return
    if any(r in out for r in _STATUS_BOOL_ROLES):
        return
    for role in _STATUS_BOOL_ROLES:
        if role in d.columns and d[role].notna().any():
            out[role] = d[role]
            return
    for role in _STATUS_CMD_FALLBACKS:
        if role in d.columns and d[role].notna().any():
            out["motor-on"] = (cb.norm_cmd(d[role], representation="fraction").fillna(0) > 0.05).astype(int)
            return


def _attach_dewpoint_line(out: dict[str, pd.Series], d: pd.DataFrame) -> None:
    """Temperature plots that show outside-air temp also get the web outdoor dewpoint line."""
    if "weather_service_air_dew_point_temperature" in out:
        return
    if not any(r in out for r in _OAT_PLOT_ROLES):
        return
    if "weather_service_air_dew_point_temperature" in d.columns and d["weather_service_air_dew_point_temperature"].notna().any():
        out["weather_service_air_dew_point_temperature"] = d["weather_service_air_dew_point_temperature"]


def _params_for_rule(rule: cb.CookbookRule, params_by_rule: dict[str, dict]) -> dict:
    p = dict(rule.defaults())
    spec = RULE_GATES.get(rule.id)
    if spec and spec.kind != "always":
        p.setdefault("require_operational_gate", 1.0)
        p.setdefault("startup_delay_min", spec.startup_delay_seconds / 60.0)
        p.setdefault("minimum_active_coverage_pct", spec.minimum_active_coverage_pct)
    else:
        p.setdefault("require_operational_gate", 0.0)
    overrides = dict(params_by_rule.get(rule.id, {}))
    # #1608: require_operational_gate is the old name of require_run_proof. The old name still switches everything off
    # (the rule's own gate too, as it always did); the new name switches only the run-proof gate.
    legacy = overrides.get("require_operational_gate")
    if "require_run_proof" not in overrides and legacy is not None:
        overrides["require_run_proof"] = legacy
    # VAV-1 spells its band zone_lo / zone_hi; the tuning catalog and the SQL say zone_t_lo / zone_t_hi, which wins
    for catalog_key, twin_key in (("zone_t_lo", "zone_lo"), ("zone_t_hi", "zone_hi")):
        if twin_key in p and catalog_key in overrides:
            overrides[twin_key] = overrides.pop(catalog_key)
    if rule.id in run_proof_gated_ids():
        p.setdefault("require_run_proof", 1.0)
    # 5.2.1: these settings were percents (50) and are fractions (0.5). An old saved value would hide the fault, so refuse it.
    for param in rule.params:
        value = overrides.get(param.key)  # None means the default
        if param.unit == "fraction (0-1)" and value is not None and not 0.0 <= float(value) <= 1.0:  # NaN fails too
            raise ValueError(f"{rule.id}: {param.key} is a fraction from 0 to 1, got {float(value):g}. "
                             f"A value saved before 5.2.1 was a percent: divide it by 100.")
    p.update(overrides)
    for source in params_by_rule.values():
        if isinstance(source, dict) and "occupancy_schedule" in source:
            p.setdefault("occupancy_schedule", source["occupancy_schedule"])
            break
    # 5.0.22: the site's occupied zone temperature range ({lo_c, hi_c} degC, the calendar's zone_band) feeds the comfort
    # pairs (VAV-1 zone_t_lo/hi, SCHED-1 comfort_low/high) under any explicit per-rule override.
    for source in params_by_rule.values():
        if isinstance(source, dict) and source.get("zone_band") is not None:
            from open_fdd.analytics.zone_band import apply_to_params, resolve_band

            band = resolve_band(source["zone_band"])
            if band["source"] == "saved":
                p = apply_to_params(p, band, explicit=overrides.keys())
            break
    # Backward-compatible master sliders/session params. Canonical GL36 ε
    # parameters remain independently adjustable; a changed legacy master
    # intentionally updates each related sensor error unless that specific
    # canonical ε was also explicitly changed.
    if "mix_tol" in overrides:
        for key in ("eps_mat", "eps_rat", "eps_oat", "eps_sat", "eps_ccet", "eps_cclt", "eps_hcet", "eps_hclt"):
            if key in p and key not in overrides:
                p[key] = float(overrides["mix_tol"])
    if "supply_tol" in overrides and "eps_sat" in p and "eps_sat" not in overrides:
        p["eps_sat"] = float(overrides["supply_tol"])
    aliases = {
        "duct_static_err": "eps_dsp",
        "airflow_err": "eps_airflow",
        "oat_rat_delta_min": "delta_t_min",
        "sat_err": "eps_sat",
        "oa_damper_econ_low": "econ_min_pos",
    }
    for legacy, canonical in aliases.items():
        if legacy in overrides and canonical in p and canonical not in overrides:
            p[canonical] = float(overrides[legacy])
    from open_fdd.role_vocab import RAW_PERCENT_KEYS

    percent_keys = {param.key for param in rule.params if param.unit == "PERCENT"}
    for key, value in list(p.items()):
        if key in percent_keys and key not in RAW_PERCENT_KEYS and isinstance(value, (int, float)) and not isinstance(value, bool):
            p[key] = float(value) / 100.0
    if "fan_hi" in overrides and "eps_vfd_spd" in p and "eps_vfd_spd" not in overrides:
        fan_hi = float(overrides["fan_hi"])
        if fan_hi > 1.5:
            fan_hi /= 100.0
        p["eps_vfd_spd"] = max(0.0, 1.0 - fan_hi)
    return p


def _ctx_from_df(df: pd.DataFrame, equipment_id: str, equipment_type: str) -> tuple[str, str, str]:
    site_id = str(df.attrs.get("site_id", ""))
    building_id = str(df.attrs.get("building_id", ""))
    eq_type = str(df.attrs.get("equipment_type", equipment_type))
    return site_id, building_id, eq_type


def run_cookbook_rule(
    rule: cb.CookbookRule,
    df: pd.DataFrame,
    *,
    equipment_id: str,
    equipment_kind: str,
    poll_seconds: float,
    params_by_rule: dict[str, dict] | None = None,
    weather: pd.DataFrame | None = None,
    site_id: str = "",
    building_id: str = "",
    equipment_type: str = "",
    require_operational_gates: bool = True,
    skip_weather_merge: bool = False,
    apply_quality: bool = True,
) -> RuleResult:
    """``apply_quality=False`` skips the role-bound / sentinel nulling of ``open_fdd.quality``. The SQL pack never applies
    it (#1253), so the SQL parity reference runs without it; the product pandas engine keeps it on."""
    from open_fdd.role_vocab import rename_columns

    params_by_rule = params_by_rule or {}
    attrs = dict(df.attrs)
    df = rename_columns(df, warn=True)
    df.attrs.update(attrs)
    stamped = equipment_type or str(df.attrs.get("equipment_type") or df.attrs.get("equipType") or "")
    eq_type = normalize_equipment_type(stamped) or "UNKNOWN"
    sid, bid, _ = _ctx_from_df(df, equipment_id, eq_type)
    sid = site_id or sid
    bid = building_id or bid

    if rule.equipment_kinds and equipment_kind not in rule.equipment_kinds:
        return not_applicable(
            rule.id,
            equipment_id,
            equipment_kind,
            site_id=sid,
            building_id=bid,
            equipment_type=eq_type,
        )

    from open_fdd.analytics.weather_resolver import inject_oa_t_for_physics, weather_source_metrics

    if skip_weather_merge:
        d = df
    else:
        d = merge_weather(df, weather)
        if rule.id == "HW-OAT-1" and weather is not None and not weather.empty and "weather_service_air_temperature" in df.columns:
            # #1782: per sample, the equipment's web OAT else the sidecar as-of (hw_oat_1.sql COALESCE), also when the
            # equipment column exists but is empty
            wx = _weather_asof(weather, d.index)
            if "weather_service_air_temperature" in wx.columns:
                d = d.copy()
                d["weather_service_air_temperature"] = pd.to_numeric(d["weather_service_air_temperature"], errors="coerce").fillna(
                    pd.to_numeric(wx["weather_service_air_temperature"], errors="coerce"))
        # OAT-METEO needs both real sources — never inject web into outdoor_air_intake_temperature for the compare.
        if rule.id != "OAT-METEO":
            d = inject_oa_t_for_physics(d)
    if rule.sensor_sweep:
        units: dict[str, str] = {}
        # an explicit sweep population (frames_from_samples(sweep_marker=...)) wins over every unit-bearing column
        role_units = d.attrs["sweep_units"] if isinstance(d.attrs.get("sweep_units"), dict) else d.attrs.get("role_units")
        explicit = isinstance(d.attrs.get("sweep_units"), dict)
        if isinstance(role_units, dict):
            units.update({str(k): str(v) for k, v in role_units.items() if v})
        column_map = d.attrs.get("column_map")
        if isinstance(column_map, dict):
            raw_units = column_map.get("units")
            if isinstance(raw_units, dict):
                units.update({str(k): str(v) for k, v in raw_units.items() if v
                              and (not explicit or str(k) in d.attrs["sweep_units"])})
        if units or explicit:
            # explicit population: exactly its columns, so an empty one sweeps nothing (a stale units_map never leaks)
            d.attrs["units_map"] = units
    if rule.id == "PID-HUNT-1":
        d = cb.with_borrowed_fan_state(d)
    # Fingerprint after params resolve; still stamp skips that happen after params exist.
    missing = _missing_roles(rule, d)
    if missing:
        notes = ""
        if rule.id == "OAT-METEO":
            notes = "SKIPPED — OAT-METEO requires both BAS outdoor_air_intake_temperature and web wx_oa_t: " + "; ".join(missing)
        pre_params = _params_for_rule(rule, params_by_rule)
        return skipped(
            rule.id,
            equipment_id,
            missing,
            notes=notes,
            site_id=sid,
            building_id=bid,
            equipment_type=eq_type,
            params_fingerprint=params_fingerprint(
                rule.id, pre_params, gates_on=require_operational_gates
            ),
        )

    sidecar: dict[str, Any] = {}
    params = {
        **_params_for_rule(rule, params_by_rule),
        "metrics_out": sidecar,
        "equipment_id": equipment_id,
        "equipment_type": eq_type,
    }
    if rule.sensor_sweep:
        from open_fdd.rules.sensor_sweep_catalog import load_role_limits

        lim = d.attrs.get("sweep_limits")
        if isinstance(lim, dict) and "roles" in lim and lim.get("version") is None:
            # attrs may carry an already-validated load_role_limits() result (no top-level version key).
            params["sweep_limits"] = lim
        elif lim is not None:
            params["sweep_limits"] = load_role_limits(lim)
        else:
            params["sweep_limits"] = load_role_limits()
        for key in ("series_ids", "units_map", "sweep_series", "sweep_units"):
            if key in d.attrs:
                params[key] = d.attrs[key]
    confirm_s = _confirm_seconds(rule, params)
    fp = params_fingerprint(rule.id, params, gates_on=require_operational_gates)
    wx_ok = weather_available(d)
    spec = RULE_GATES.get(rule.id)

    from open_fdd.quality import assess_frame, apply_normalized
    from open_fdd.rules.operational_gate import (
        COMPRESSOR_ROLES,
        FAN_CMD_FALLBACK,
        FAN_PROOF_ROLES,
        PUMP_CMD_FALLBACK,
        PUMP_PROOF_ROLES,
    )

    q_roles = list(dict.fromkeys(list(rule.required_roles) + list(rule.optional_roles)))
    # FCU pass-through setpoints are exempt from the generic role-bound screen so
    # FCU-DEADBAND / FCU-SENSOR-NULL see the raw setpoint (a null is the signal there).
    if rule.id.startswith("FCU-"):
        q_roles = [
            role
            for role in q_roles
            if role not in {"zone_air_temperature_setpoint", "zone_cooling_air_temperature_setpoint", "zone_heating_air_temperature_setpoint"}
        ]
    q_roles.extend(FAN_PROOF_ROLES)
    q_roles.extend(FAN_CMD_FALLBACK)
    q_roles.extend(PUMP_PROOF_ROLES)
    q_roles.extend(PUMP_CMD_FALLBACK)
    q_roles.extend(COMPRESSOR_ROLES)
    q_roles = list(dict.fromkeys(q_roles))
    quality = assess_frame(d, [r for r in q_roles if r in d.columns])
    min_cov = float(params.get("min_valid_coverage", 0.5))
    req_cov = [
        quality.roles[r].valid_coverage
        for r in rule.required_roles
        if r in quality.roles
    ]
    worst_req = min(req_cov) if req_cov else 1.0
    if apply_quality and req_cov and worst_req <= 0.0:
        return skipped(
            rule.id,
            equipment_id,
            [r for r in rule.required_roles if r in quality.roles and quality.roles[r].valid_coverage <= 0],
            notes="SKIPPED — no valid samples after quality normalization",
            site_id=sid,
            building_id=bid,
            equipment_type=eq_type,
            params_fingerprint=fp,
        )
    pre_quality = d
    if apply_quality:
        d = apply_normalized(d, quality, attach_raw_and_flags=False)
        if rule.id == "HW-OAT-1":
            # #1782: proof that quality nulled entirely (a sentinel on a dead sensor) is no proof: skipped, never a PASS
            gone = _missing_roles(rule, d)
            if gone:
                return skipped(
                    rule.id,
                    equipment_id,
                    gone,
                    notes="SKIPPED — no valid samples after quality normalization",
                    site_id=sid,
                    building_id=bid,
                    equipment_type=eq_type,
                    params_fingerprint=fp,
                )
    if rule.sensor_sweep:
        # #1673: the SQL sweeps judge the stored SI values (masked only by unit). A value quality calls out of range is
        # exactly what SV-RANGE / SV-SPIKE assess; nulling it first hid it, and turned it into a gap (now SV-STALE's).
        swept = [c for c in cb.SWEEP_SENSOR_ROLES if c in pre_quality.columns and c in d.columns]
        if swept:
            d = d.copy()
            d[swept] = pre_quality[swept]

    try:
        active, gate_meta = resolve_operational_mask(
            d,
            rule.id,
            poll_seconds=poll_seconds,
            params=params,
            gate_enabled=require_operational_gates,
        )
        if gate_meta.get("missing_proof") and run_proof_gate_on(rule.id, params, require_operational_gates):
            # the hydronic proof roles are absent: the resolved run proof (own or feeding equipment) is the proof
            from open_fdd.run_proof import derive_run_proof, proof_on

            rp_series, rp_src = derive_run_proof(d)
            if rp_series is not None:
                # #1631: the fallback proof gets the rule's startup delay too, like the hydronic proof it replaces
                from open_fdd.rules.operational_gate import apply_startup_delay

                delay = float(params.get("startup_delay_min", (spec.startup_delay_seconds if spec else 0.0) / 60.0)) * 60.0
                active = apply_startup_delay(proof_on(rp_series), poll_seconds, delay)
                gate_meta = {**gate_meta, "missing_proof": False, "gate_applied": True, "gate_source": rp_src,
                             "startup_delay_seconds": delay,
                             "active_sample_count": int(active.sum()),
                             "active_coverage_pct": round(100.0 * float(active.mean()), 1) if len(active) else 0.0}
        if gate_meta.get("missing_proof"):
            return skipped(
                rule.id,
                equipment_id,
                ["operational-proof"],
                notes=(
                    "SKIPPED_MISSING_ROLES — hydronic/plant rule has no pump, flow, "
                    "chiller status, current, or power proof"
                ),
                site_id=sid,
                building_id=bid,
                equipment_type=eq_type,
                params_fingerprint=fp,
            )
        if should_skip_equipment_off(gate_meta, params, spec):
            return equipment_off(
                rule.id,
                equipment_id,
                site_id=sid,
                building_id=bid,
                equipment_type=eq_type,
                metrics={**gate_meta, **weather_source_metrics(d)},
                notes=(
                    f"SKIPPED_EQUIPMENT_OFF — operational gate '{gate_meta.get('gate_kind')}' "
                    f"via {gate_meta.get('gate_source')}: no proven-on samples."
                ),
                params_fingerprint=fp,
            )
        if (
            rule.id in ("VAV-1", "ZONE-CO2-HI", "ZONE-RH", "ZONE-TEMP-SP")
            and gate_meta.get("gate_source") == "ungated_no_occ"
            and float(params.get("require_occupied", 1.0)) >= 0.5
        ):
            from open_fdd.rules.base import not_assessed_no_occupancy

            return not_assessed_no_occupancy(
                rule.id,
                equipment_id,
                site_id=sid,
                building_id=bid,
                equipment_type=eq_type,
                params_fingerprint=fp,
            )

        if rule.id == "ZONE-RH":
            # #1991 / #2026: no humidity role at all → SKIPPED (SQL fault_hours NULL when SUM(assessed)=0).
            # An air handler (return-air RH, no zone sensor) with no fan point bound cannot prove the fan: not assessed,
            # as the SQL (fault_hours NULL). A zone sensor path is unchanged.
            def _any(col):
                return col in d.columns and bool(pd.to_numeric(d[col], errors="coerce").notna().any())

            if not _any("zone_air_relative_humidity") and not _any("return_air_relative_humidity"):
                return skipped(
                    rule.id, equipment_id, ["zone_air_relative_humidity|return_air_relative_humidity"],
                    site_id=sid, building_id=bid, equipment_type=eq_type, params_fingerprint=fp,
                )
            if not _any("zone_air_relative_humidity") and _any("return_air_relative_humidity")                     and not _any("supply_fan_operating_status") and not _any("supply_fan_command"):
                return skipped(
                    rule.id, equipment_id, ["supply_fan_operating_status|supply_fan_command"],
                    site_id=sid, building_id=bid, equipment_type=eq_type, params_fingerprint=fp,
                )

        proof_ok = None
        if run_proof_gate_on(rule.id, params, require_operational_gates):
            # #1608: the one run-proof gate. No proof bound or resolvable -> SKIPPED no_run_proof, never a silent PASS.
            from open_fdd.run_proof import derive_run_proof, proof_on

            proof, proof_src = derive_run_proof(d)
            if proof is None:
                return skipped_no_run_proof(
                    rule.id, equipment_id, site_id=sid, building_id=bid, equipment_type=eq_type,
                    params_fingerprint=fp,
                )
            proof_ok = proof_on(proof)
            gate_meta = {**gate_meta, "run_proof_source": proof_src}
            held = _eligible_hold_seconds(d.index)
            if rule.id == "ECON-2" and not (proof_ok if held is None else proof_ok & (held > 0.0)).any():
                # no other gate on this rule: never proven on is no result, as in the SQL, not an assessed zero
                return equipment_off(
                    rule.id, equipment_id, site_id=sid, building_id=bid, equipment_type=eq_type,
                    metrics={**gate_meta, **weather_source_metrics(d)},
                    notes=f"SKIPPED_EQUIPMENT_OFF — run proof via {proof_src}: no proven-on samples.",
                    params_fingerprint=fp,
                )
        mode_known = None
        if gate_meta.get("gate_applied") and gate_meta.get("gate_kind") == "control_loop":
            # #1922: an unknown mode is out of the fault_pct denominator too (SQL held_seconds 0)
            from open_fdd.rules.operational_gate import control_loop_mode_state

            state = control_loop_mode_state(d)
            mode_known = state[0] if state is not None else None

        def _with_mode(base):
            return base if mode_known is None else base & mode_known

        if rule.sensor_sweep and not require_operational_gates:
            # the global switch off means ungated everywhere: sweeps gate inside the rule, so tell them too
            params = {**params, "require_run_proof": 0}
        if rule.id == "ECON-3":
            raw = econ3_compute(d, params, poll_seconds, wx_ok)
        elif rule.id == "OAT-METEO":
            # Compare real BAS vs web — restore bas_oa_t into outdoor_air_intake_temperature if needed
            if "bas-outside-air-temp" in d.columns and d["bas-outside-air-temp"].notna().any():
                d = d.copy()
                d["outdoor_air_intake_temperature"] = d["bas-outside-air-temp"]
            raw = rule.compute(d, params, poll_seconds)
        else:
            if rule.id == "VAV-4":
                # #1959: the 1.5 h sustain counts continuous assessed time. A gate break (fan off, mode off or unknown, no run
                # proof) restarts it, as the SQL streak does: hand the rule the gate its sustain window must run inside.
                gate = active.reindex(d.index).fillna(False)
                if proof_ok is not None:
                    gate = gate & proof_ok.reindex(d.index).fillna(False)
                params["sustain_gate"] = gate.astype(bool)
            raw = rule.compute(d, params, poll_seconds)
        raw = raw.reindex(d.index).fillna(False).astype(bool)
        if proof_ok is not None and not rule.sensor_sweep:
            raw = raw & proof_ok.reindex(d.index).fillna(False)      # off samples never count (sweeps gate inside)
        metrics: dict[str, Any] = {**dict(gate_meta), **weather_source_metrics(d), **sidecar}
        sweep_result = None
        metrics["quality"] = quality.summary()
        metrics["quality_confidence"] = quality.quality_confidence
        if worst_req < min_cov:
            metrics["quality_below_minimum"] = True
            metrics["quality_confidence"] = min(quality.quality_confidence, worst_req)
        use_active = bool(gate_meta.get("gate_applied"))
        if rule.id == "ECON-3":
            src = sidecar.get("econ3_weather_source", "")
            metrics["weather_gate"] = src
            metrics["weather_gate_detail"] = (
                "web dewpoint/RH" if src in {"web_dewpoint", "web_db_rh_magnus"} else "missing"
            )
        if rule.id == "ECON-7":
            src = sidecar.get("econ7_weather_source", "")
            metrics["weather_gate"] = src
            metrics["weather_gate_detail"] = (
                "web dewpoint/RH" if src in {"web_dewpoint", "web_db_rh_magnus"} else "missing"
            )
            if sidecar.get("econ7_proof"):
                metrics["cooling_proof"] = sidecar.get("econ7_proof")
        if rule.sensor_sweep:
            portable = sidecar.get("sv_rate_portable_evidence")
            if rule.id in {"SV-RATE", "SV-SLEW"} and portable is not None:
                metrics["sensors_checked"] = sorted({e["role"] for e in portable})
                metrics["sv_rate_evidence"] = portable
                metrics["sv_sweep_evidence"] = portable
                metrics["sv_sweep_confirmed_roles"] = [
                    r["role"] for r in portable if float(r.get("fault_hours") or 0) > 0
                ]
            elif rule.id in {"SV-RATE", "SV-SLEW"} and sidecar.get("sv_rate_sql_screening"):
                metrics["sensors_checked"] = [r for r in cb.SWEEP_SENSOR_ROLES if r in d.columns]
                rate_ev = list(sidecar.get("sv_rate_evidence") or [])
                metrics["sv_rate_evidence"] = rate_ev
                metrics["sv_sweep_evidence"] = rate_ev
                metrics["sv_sweep_confirmed_roles"] = [
                    r["role"] for r in rate_ev if float(r.get("fault_hours") or 0) > 0
                ]
            else:
                metrics["sensors_checked"] = [r for r in cb.SWEEP_SENSOR_ROLES if r in d.columns]
                sweep_result = cb.confirm_sensor_sweep_segments(
                    d, confirm_seconds=confirm_s, segments=sidecar.get("sv_sweep_segments"), p=params
                )
                metrics["sv_sweep_evidence"] = sweep_result["evidence"]
                metrics["sv_sweep_confirmed_roles"] = sweep_result["confirmed_roles"]
        elif rule.id in {"SV-RATE", "SV-SLEW"}:
            from open_fdd.rules.sensor_rate import RATEABLE_ROLES

            metrics["sensors_checked"] = [r for r in RATEABLE_ROLES if r in d.columns and d[r].notna().any()]
        if rule.control_output_sweep:
            metrics["outputs_checked"] = [r for r in cb.CONTROL_OUTPUT_ROLES if r in d.columns]
        if d.attrs.get("oa_t_injected_from"):
            metrics["oa_t_injected_from"] = d.attrs["oa_t_injected_from"]
        for side_key, metric_key in (
            ("mech_oat1_weather_source", "weather_source"),
            ("mech_oat1_proof", "mech_proof"),
            ("hw_oat1_weather_source", "weather_source"),
            ("hw_oat1_proof", "hw_proof"),
            ("econ6_weather_source", "weather_source"),
            ("chw_noload_proof", "mech_proof"),
        ):
            if sidecar.get(side_key):
                metrics[metric_key] = sidecar[side_key]
        if rule.id == "SCHED-MOTOR-OFFHRS" and "sched_motor_assessed" in sidecar:
            assessed = sidecar["sched_motor_assessed"].reindex(d.index).fillna(False).astype(bool)
            held = _eligible_hold_seconds(d.index)
            if held is not None:
                pct_mask_val = assessed & (held > 0.0)
            else:
                pct_mask_val = assessed
        elif proof_ok is not None:
            pct_mask_val = _with_mode(proof_ok)
        elif rule.id in run_proof_gated_ids():
            # Disabled equipment run-proof: every mode-valid sample (SQL still fans out fan_on proof_active).
            pct_mask_val = _with_mode(pd.Series(True, index=d.index))
        else:
            pct_mask_val = None
        if pct_mask_val is not None and rule.id in cb.FAN_STATE_RULES:
            # #2124: the SQL ``proof_active`` reads the fan too, also when require_run_proof=0
            pct_mask_val = pct_mask_val & cb.fan_active_mask(rule.id, d)
        elif pct_mask_val is not None and rule.id == "TRIM-1":
            # TRIM-1 SQL proof_active: proven-off fan_on=0 never counts; unknown fan keeps run-proof fallback in base.
            pct_mask_val = pct_mask_val & (cb.fan_on_tri_state(d) != 0)
        unknown_input = cb.required_input_unknown_mask(rule, d)
        raw = raw & ~unknown_input    # unknown is neither a pass nor a fault
        unknown_sp = cb.setpoint_unknown_mask(rule.id, d, params) & ~raw
        if unknown_input.any():
            pct_mask_val = ~unknown_input if pct_mask_val is None else pct_mask_val & ~unknown_input
        if unknown_sp.any():
            pct_mask_val = ~unknown_sp if pct_mask_val is None else pct_mask_val & ~unknown_sp
        result = finalize_result(
            rule.id,
            equipment_id,
            raw,
            poll_seconds,
            confirm_s,
            site_id=sid,
            building_id=bid,
            equipment_type=eq_type,
            metrics=metrics,
            plot_series=_plot_series_for_rule(rule, d),
            active_mask=active if use_active else None,
            params_fingerprint=fp,
            pct_mask=pct_mask_val,
        )
        never_active = (rule.id in cb.NO_ACTIVE_TIME_NOT_ASSESSED and pct_mask_val is not None
                        and hours_true(pct_mask_val.reindex(d.index).fillna(False).astype(bool), poll_seconds) <= 0.0)
        if never_active and proof_ok is not None and hours_true(proof_ok.reindex(d.index).fillna(False).astype(bool), poll_seconds) <= 0.0:
            return equipment_off(
                rule.id, equipment_id, site_id=sid, building_id=bid, equipment_type=eq_type, metrics=result.metrics,
                notes="SKIPPED_EQUIPMENT_OFF — the equipment was never proven on.", params_fingerprint=fp,
            )
        if (unknown_sp | unknown_input).any() and never_active:
            why = "setpoint_unknown" if unknown_sp.any() else "input_unknown"
            result.status = f"NOT_ASSESSED_{why.upper()}"
            result.fault_hours = None
            result.fault_pct = None
            what = "the setpoint" if unknown_sp.any() else "a required input"
            result.notes = f"NOT ASSESSED — {what} is unknown whenever the equipment runs"
            result.metrics["assessment"] = why
        why_attr = ("coil_perf_assessment" if rule.id == "COIL-PERF"
                    else "xs_assessment" if rule.id in {"XS-MIX", "XS-COPY", "XS-CLIP"}
                    else "fcu_mode_assessment" if rule.id == "FCU-MODE-CYCLE" else None)
        if why_attr and sidecar.get(why_attr, "assessed") != "assessed":
            # #1641 / #1780: missing inputs (no coil valve, no temperature pair, ...) or no valve ever open: never an assessed zero
            why = sidecar[why_attr]
            result.status = f"NOT_ASSESSED_{why.upper()}"
            result.fault_hours = None
            result.fault_pct = None
            result.notes = f"NOT ASSESSED — {why.replace('_', ' ')}"
            result.metrics["assessment"] = why
        if rule.id == "FILTER-LOAD":
            # #1783: which path judged the filter; a thin fan-effort baseline is not assessable, never an assessed zero
            why = sidecar.get("filter_load_assessment", "filter_dp")
            result.metrics["filter_path"] = "fan_effort" if why == "insufficient_baseline" else why
            result.metrics["assessment"] = why if why == "insufficient_baseline" else "assessed"
            if why == "insufficient_baseline":
                result.status = "NOT_ASSESSED_INSUFFICIENT_BASELINE"
                result.fault_hours = None
                result.fault_pct = None
                result.notes = "NOT ASSESSED — under 4 h of fan-effort baseline"
            elif why == "fan_effort" and result.status == "FAULT":
                result.notes = f"Advisory (fan effort, no filter DP): {result.notes}"
        if rule.id == "SHORT-CYCLE":
            # #1781: no run status -> skipped (never a silent pass); a trend too coarse to count cycles -> not assessed;
            # a fault found on a coarse trend is a floor (the counts can only be higher)
            why = sidecar.get("short_cycle_assessment", "assessed")
            result.metrics["assessment"] = why
            result.metrics["run_status_source"] = sidecar.get("short_cycle_proof", "")
            if why == "no_run_status":
                result.status = "SKIPPED_MISSING_ROLES"
                result.applicable = False
                result.missing_roles = ["boiler_operating_status|compressor_operating_status|chiller_operating_status|chiller_electric_current|chiller_electric_power"]
                result.fault_hours = None
                result.fault_pct = None
                result.notes = "SKIPPED — no boiler / compressor / chiller run status, current or power"
            elif why == "insufficient_trend":
                result.status = "NOT_ASSESSED_INSUFFICIENT_TREND"
                result.fault_hours = None
                result.fault_pct = None
                result.notes = "NOT ASSESSED — run-status trend too coarse (or too short) to count cycles"
            elif why == "coarse_floor":
                result.notes += " (coarse trend: start counts are a floor)"
        if rule.id == "SCHED-247" and metrics.get("assessment") not in (None, "assessed"):
            # #1670: too little known proof for an always-on verdict; unknown is never an assessed zero
            result.status = "NOT_ASSESSED_INSUFFICIENT_PROOF"
            result.fault_hours = None
            result.fault_pct = None
            result.notes = (f"NOT ASSESSED — {metrics['assessment']}: {metrics.get('proven_on_hours', 0) + metrics.get('proven_off_hours', 0):.1f} h "
                            f"of known run proof in a {metrics.get('window_hours', 0):.1f} h window (needs 90% of max(window, 24 h))")
        if rule.id == "SCHED-MOTOR-OFFHRS":
            # Use unrounded eligible holds: active_hours is rounded to 6 dp and sub-ms coverage must not flip to unassessed.
            if pct_mask_val is not None:
                covered_raw = hours_true(pct_mask_val.reindex(d.index).fillna(False).astype(bool), poll_seconds)
            else:
                covered_raw = 0.0
            if covered_raw <= 0.0:
                # #2124: valid inputs on isolated samples are not assessable without a positive forward hold.
                result.status = "NOT_ASSESSED_NO_COVERED_TIME"
                result.fault_hours = None
                result.fault_pct = None
                result.notes = "NOT ASSESSED — no assessable interval (zero covered time)"
                result.metrics["assessment"] = "no_covered_time"
        if sweep_result is not None:
            result.raw_fault = sweep_result["raw_mask"]
            result.confirmed_fault = sweep_result["confirmed_mask"]
            result.fault_sample_count = int(result.confirmed_fault.sum())
            result.fault_hours = float(sweep_result["fault_hours"])
            result.status = "FAULT" if result.fault_sample_count else "PASS"
            result.notes = f"{result.fault_hours:.1f}h fault" if result.fault_sample_count else "No confirmed faults"
        elif rule.id in {"SV-RATE", "SV-SLEW"} and sidecar.get("sv_rate_sql_screening"):
            rate_ev = list(sidecar.get("sv_rate_evidence") or [])
            total_fh = sum(float(r.get("fault_hours") or 0) for r in rate_ev)
            conf_mask = sidecar.get("sv_rate_confirmed_mask")
            if isinstance(conf_mask, pd.Series):
                result.raw_fault = conf_mask.reindex(d.index).fillna(False).astype(bool)
                result.confirmed_fault = result.raw_fault
                result.fault_sample_count = int(result.confirmed_fault.sum())
            result.fault_hours = round(total_fh, 2)
            result.status = "FAULT" if total_fh > 0 else "PASS"
            pct_base = float((metrics.get("active_hours") if metrics else None) or 0.0)
            if not pct_base and proof_ok is not None:
                pct_base = hours_true(proof_ok.reindex(d.index).fillna(False), poll_seconds)
            if not pct_base:
                pct_base = hours_true(pd.Series(True, index=d.index), poll_seconds)
            if sidecar.get("sv_rate_sql_screening"):
                # Screening fault hours use irregular sample holds; sparse flags on the poll grid under-count.
                union_h = float(total_fh)
            elif isinstance(conf_mask, pd.Series):
                union_h = hours_true(result.confirmed_fault, poll_seconds)
            else:
                union_h = 0.0
            result.fault_pct = round(100.0 * union_h / pct_base, 2) if pct_base else 0.0
            result.notes = f"{total_fh:.1f}h fault" if total_fh > 0 else "No confirmed faults"
        return result
    except Exception as exc:
        return error_result(
            rule.id,
            equipment_id,
            exc,
            site_id=sid,
            building_id=bid,
            equipment_type=eq_type,
            params_fingerprint=fp,
        )


def run_all_cookbook_rules(
    df: pd.DataFrame,
    *,
    equipment_id: str,
    poll_seconds: float,
    params_by_rule: dict[str, dict] | None = None,
    weather: pd.DataFrame | None = None,
    site_id: str = "",
    building_id: str = "",
    equipment_type: str = "",
    require_operational_gates: bool = True,
) -> list[RuleResult]:
    from open_fdd.analytics.weather_resolver import inject_oa_t_for_physics

    eq_type = resolve_equipment_type(
        equipment_id, df=df, explicit=equipment_type or None
    )
    kind = infer_equipment_kind(equipment_id, equipment_type=eq_type, df=df)
    # Merge weather once per equipment (not once per rule).
    d_merged = merge_weather(df, weather)
    d_physics = inject_oa_t_for_physics(d_merged)
    return [
        run_cookbook_rule(
            rule,
            d_merged if rule.id == "OAT-METEO" else d_physics,
            equipment_id=equipment_id,
            equipment_kind=kind,
            poll_seconds=poll_seconds,
            params_by_rule=params_by_rule,
            weather=None,
            site_id=site_id,
            building_id=building_id,
            equipment_type=eq_type,
            require_operational_gates=require_operational_gates,
            skip_weather_merge=True,
        )
        for rule in RULES  # canonical + CUSTOM-* (assigned below via active_rules)
    ]


def run_batch(
    equipment_frames: dict[str, pd.DataFrame],
    *,
    params_by_rule: dict[str, dict] | None = None,
    weather: pd.DataFrame | None = None,
    equipment_filter: set[str] | None = None,
    building_filter: str | None = None,
    site_filter: str | None = None,
    vav_to_ahu: dict[str, str] | None = None,
) -> list[RuleResult]:
    """Run all cookbook rules for each equipment in scope — no silent omission."""
    from open_fdd.analytics.load_satisfaction import aggregate_load_satisfaction

    # Optional topology: copy parent AHU SAT onto VAV frames as air_handling_unit_discharge_air_temperature
    rm: dict = {}
    for eq_id, raw_df in equipment_frames.items():
        block = (raw_df.attrs.get("_role_map") or {}).get(eq_id)
        if isinstance(block, dict):
            rm[eq_id] = block
        # Also accept flat attrs role_map
        if not block and isinstance(raw_df.attrs.get("_role_map"), dict):
            rm.update({k: v for k, v in raw_df.attrs["_role_map"].items() if isinstance(v, dict)})

    if vav_to_ahu:
        try:
            from open_fdd.analytics.topology_enrich import (
                enrich_frames_with_ahu_feeds,
                stamp_feed_attrs,
            )
        except ImportError:
            # Host apps may still keep a local topology_enrich module.
            try:
                from app.topology_enrich import (  # type: ignore
                    enrich_frames_with_ahu_feeds,
                    stamp_feed_attrs,
                )
            except ImportError:
                enrich_frames_with_ahu_feeds = None  # type: ignore[assignment]
                stamp_feed_attrs = None  # type: ignore[assignment]
        if stamp_feed_attrs is not None and enrich_frames_with_ahu_feeds is not None:
            stamp_feed_attrs(equipment_frames, vav_to_ahu)
            enrich_frames_with_ahu_feeds(equipment_frames, vav_to_ahu, role_map=rm)

    # Comfort band from CHW-NOLOAD / VAV-1 params when present
    comfort_lo = 20.555556
    comfort_hi = 23.888889
    sat_band = 1.111111
    pbr = params_by_rule or {}
    for rid in ("CHW-NOLOAD-1", "VAV-1", "SCHED-1"):
        block = pbr.get(rid) or {}
        if "comfort_low" in block:
            comfort_lo = float(block["comfort_low"])
        if "comfort_high" in block:
            comfort_hi = float(block["comfort_high"])
        for lo_key, hi_key in (("zone_lo", "zone_hi"), ("zone_t_lo", "zone_t_hi")):
            comfort_lo = float(block.get(lo_key, comfort_lo))
            comfort_hi = float(block.get(hi_key, comfort_hi))
        if "sat_band" in block:
            sat_band = float(block["sat_band"])
    aggregate_load_satisfaction(
        equipment_frames,
        rm,
        comfort_low=comfort_lo,
        comfort_high=comfort_hi,
        sat_band=sat_band,
    )

    results: list[RuleResult] = []
    for eq_id, raw_df in sorted(equipment_frames.items()):
        if equipment_filter is not None and eq_id not in equipment_filter:
            continue
        sid = str(raw_df.attrs.get("site_id", ""))
        bid = str(raw_df.attrs.get("building_id", ""))
        if site_filter and sid and sid != site_filter:
            continue
        if building_filter and bid and bid != building_filter:
            continue
        from open_fdd.analytics.role_map import apply_role_map

        role_map = raw_df.attrs.get("_role_map") or {}
        mapped = apply_role_map(raw_df, eq_id, role_map)
        mapped.attrs.update(raw_df.attrs)
        mapped.attrs["equipment_id"] = eq_id
        # Preserve topology-enriched air_handling_unit_discharge_air_temperature if apply_role_map dropped it
        if "air_handling_unit_discharge_air_temperature" in raw_df.columns and "air_handling_unit_discharge_air_temperature" not in mapped.columns:
            mapped["air_handling_unit_discharge_air_temperature"] = raw_df["air_handling_unit_discharge_air_temperature"]
        poll = float(raw_df.attrs.get("poll_seconds") or 300.0)
        eq_type = resolve_equipment_type(eq_id, df=raw_df, role_map=role_map)
        results.extend(
            run_all_cookbook_rules(
                mapped,
                equipment_id=eq_id,
                poll_seconds=poll,
                params_by_rule=params_by_rule,
                weather=weather,
                site_id=sid,
                building_id=bid,
                equipment_type=eq_type,
            )
        )
    return results


from open_fdd.rules.custom_registry import active_rules, active_rules_by_id

RULES = active_rules()
RULES_BY_ID = active_rules_by_id()
catalog = cb.catalog
