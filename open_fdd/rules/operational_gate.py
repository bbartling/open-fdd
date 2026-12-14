"""Equipment-specific operational gates for the 50-rule pandas cookbook.

Do not use one universal motor filter. Prefer status/proof roles over command.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd

from open_fdd.rules.cookbook_catalog import FAN_ON_MIN, as_bool, norm_cmd

#: The operating-mode on level (a 0-1 mode status above it is on). Equal to FAN_ON_MIN by value only: a different quantity.
MODE_ON_MIN = 0.05

GateKind = Literal[
    "always",
    "fan_running",
    "hydronic_flow",
    "compressor",
    "conditional",
    "control_loop",
    "equipment_energized",  # fan proof, else plant pump, else compressor
]


@dataclass(frozen=True)
class GateSpec:
    kind: GateKind
    startup_delay_seconds: float = 0.0
    # Default 5%: skip only when essentially off. Raise via UI to require more coverage.
    minimum_active_coverage_pct: float = 5.0
    command_fallback_allowed: bool = True


# Registry: every canonical rule id → gate (PID-HUNT-1 replaced SV-4).
# Mechanical FDD: fan_running (air) or hydronic_flow (plant). Sensor sweeps use
# equipment_energized (fan → pump → compressor). Exceptions that must see off
# samples: SCHED-1 (unoccupied fan runtime), CMD-1 (cmd/status mismatch),
# OAT-METEO / WX-1 (weather, not equipment-energized faults).
#: rules scored only while occupied, with VAV-1's occupancy handling (no model or schedule: NOT_ASSESSED_NO_OCCUPANCY)
ZONE_OCCUPIED_RULES = ("VAV-1", "ZONE-CO2-HI", "ZONE-RH", "ZONE-TEMP-SP")

RULE_GATES: dict[str, GateSpec] = {
    # SQL sensor sweeps have their own elapsed semantics; only flatline applies
    # the optional point-priority energized condition inside its raw signal.
    "SV-RANGE": GateSpec("always"),
    "SV-FLATLINE": GateSpec("always"),
    "SV-SPIKE": GateSpec("always"),
    "SV-STALE": GateSpec("always"),  # dead feed must be visible even when motors are off
    "SV-RATE": GateSpec("always"),  # state is classified inside the rule; need off/transient samples
    "PID-HUNT-1": GateSpec("control_loop", startup_delay_seconds=300),
    "FC1": GateSpec("fan_running", startup_delay_seconds=300),
    "FC2": GateSpec("fan_running", startup_delay_seconds=600),
    "FC3": GateSpec("fan_running", startup_delay_seconds=600),
    "FC4": GateSpec("control_loop", startup_delay_seconds=300),
    "FC5": GateSpec("fan_running", startup_delay_seconds=600),
    "FC6": GateSpec("fan_running", startup_delay_seconds=600),
    "FC7": GateSpec("fan_running", startup_delay_seconds=600),
    "FC8": GateSpec("fan_running", startup_delay_seconds=600),
    "FC9": GateSpec("fan_running", startup_delay_seconds=600),
    "FC10": GateSpec("fan_running", startup_delay_seconds=600),
    "FC11": GateSpec("fan_running", startup_delay_seconds=600),
    "FC12": GateSpec("fan_running", startup_delay_seconds=600),
    "FC13": GateSpec("fan_running", startup_delay_seconds=600),
    "FC14": GateSpec("fan_running", startup_delay_seconds=600),
    "FC15": GateSpec("fan_running", startup_delay_seconds=600),
    "AHU-SATDEV": GateSpec("fan_running", startup_delay_seconds=600),
    "AHU-DUCTHI": GateSpec("conditional", startup_delay_seconds=0),
    "AHU-SIMUL": GateSpec("fan_running", startup_delay_seconds=300),
    "OAT-METEO": GateSpec("always"),
    "ECON-1": GateSpec("fan_running", startup_delay_seconds=600),
    "ECON-2": GateSpec("fan_running", startup_delay_seconds=300),
    "ECON-3": GateSpec("fan_running", startup_delay_seconds=600),
    "ECON-4": GateSpec("fan_running", startup_delay_seconds=600),
    "ECON-5": GateSpec("fan_running", startup_delay_seconds=600),
    "ECON-6": GateSpec("fan_running", startup_delay_seconds=600),
    "ECON-7": GateSpec("fan_running", startup_delay_seconds=600),
    "MECH-OAT-1": GateSpec("always"),  # needs cold-weather samples even if proof drops
    "CHW-NOLOAD-1": GateSpec("always"),  # confirmation delay is 30 min; do not pre-filter offs
    "VAV-1": GateSpec("conditional"),
    "ZONE-CO2-HI": GateSpec("conditional"),
    "ZONE-RH": GateSpec("conditional"),
    "ZONE-TEMP-SP": GateSpec("conditional"),
    "VAV-2": GateSpec("always"),
    "VAV-3": GateSpec("fan_running", startup_delay_seconds=300),
    "VAV-4": GateSpec("control_loop", startup_delay_seconds=300),
    "VAV-5": GateSpec("fan_running", startup_delay_seconds=300),
    "VAV-6": GateSpec("fan_running", startup_delay_seconds=300),
    "VAV-REHEAT": GateSpec("fan_running", startup_delay_seconds=600),
    "VAV-REHEAT-LEAK": GateSpec("fan_running"),  # no startup holdoff: SQL has none, so pandas == SQL
    "VAV-AHU-LEAVE": GateSpec("fan_running", startup_delay_seconds=600),
    "VAV-7": GateSpec("fan_running", startup_delay_seconds=300),
    "CHW-1": GateSpec("hydronic_flow", startup_delay_seconds=900),
    "CHW-2": GateSpec("hydronic_flow", startup_delay_seconds=300),
    "CHW-3": GateSpec("hydronic_flow", startup_delay_seconds=600),
    "CHW-4": GateSpec("hydronic_flow", startup_delay_seconds=300),
    "HP-1": GateSpec("compressor", startup_delay_seconds=600),
    "WX-1": GateSpec("always"),
    "CW-OPT-1": GateSpec("hydronic_flow", startup_delay_seconds=600),
    "CW-APR-1": GateSpec("hydronic_flow", startup_delay_seconds=600),
    "CW-FAN-1": GateSpec("hydronic_flow", startup_delay_seconds=600),
    "TRIM-1": GateSpec("fan_running", startup_delay_seconds=300),
    "TRIM-3": GateSpec("hydronic_flow", startup_delay_seconds=600),
    "TRIM-4": GateSpec("hydronic_flow", startup_delay_seconds=600),
    "SCHED-1": GateSpec("always"),
    "SCHED-247": GateSpec("always"),  # always-on detection must see the full window
    "SCHED-MOTOR-OFFHRS": GateSpec("always"),  # the motor proof is the signal (unoccupied runtime)
    "RESET-1": GateSpec("fan_running", startup_delay_seconds=300),
    "CMD-1": GateSpec("always"),
    "OA-1": GateSpec("fan_running", startup_delay_seconds=600),
    "DMP-1": GateSpec("conditional", startup_delay_seconds=300),
    "VLV-1": GateSpec("conditional", startup_delay_seconds=300),
}


FAN_PROOF_ROLES = (
    "supply_fan_operating_status",
    "fan-speed-feedback",
    "fan-current",
    "fan-power",
    "airflow-proof",
)
FAN_CMD_FALLBACK = ("supply_fan_command",)

PUMP_PROOF_ROLES = (
    "pump_operating_status",
    "chilled_water_pump_operating_status",
    "hw-pump-status",
    "chiller_operating_status",
    "compressor_operating_status",
    "pump-speed-feedback",
    "pump-current",
    "chiller_electric_current",
    "chiller_electric_current",
    "pump-power",
    "chiller_electric_power",
    "chilled_water_volume_flow_rate",
    "water-flow",
)
PUMP_CMD_FALLBACK = ("pump-cmd", "chilled_water_pump_command", "hw-pump-cmd")

VAV_AIRFLOW_PROOF_LPS = 23.59735  # L/s (SI); sql/fdd/runtime_defaults.json VAV_AIRFLOW_PROOF_LPS (VAV-4, VAV-7 SQL)
#: #1922: how long a missing operating_mode_status sample carries the last known mode (s); past it the sample is unknown
#: (not assessable). sql/fdd/runtime_defaults.json MODE_HOLD_SECONDS, equal to MAX_GAP_HOURS (the run-proof as-of bound).
MODE_HOLD_SECONDS = 3600.0

COMPRESSOR_ROLES = ("compressor_operating_status", "equipment-enable", "supply_fan_operating_status", "supply_fan_command")


def _series_on(series: pd.Series, *, threshold: float = FAN_ON_MIN) -> pd.Series:
    num = pd.to_numeric(series, errors="coerce")
    if num.notna().any():
        return num.fillna(0) > threshold      # status 0/1 and command fraction 0-1 (input contract): no magnitude guess
    return as_bool(series)


def held_input_state(
    df: pd.DataFrame,
    column: str,
    *,
    poll_seconds: float = 300.0,
    hold_seconds: float | None = None,
    bound_when_all_null: bool = False,
) -> tuple[pd.Series, pd.Series] | None:
    """(known, carried_value) for a scalar input column (ADR-015), or None when the role is not bound.

    A missing sample is UNKNOWN: the last known value carries forward for ``hold_seconds`` (3600 s by default, equal to
    ``MODE_HOLD_SECONDS`` and ``MAX_GAP_HOURS``), then ``known`` is False. Callers must read ``known`` before interpreting
    ``carried_value``. A column with no non-null value at all is not bound (``None``).
    """
    if column not in df.columns:
        return None
    values = df[column]
    num = pd.to_numeric(values, errors="coerce")
    has_text = values.notna() & num.isna()
    if not num.notna().any() and not has_text.any():
        if not bound_when_all_null:
            return None
        known = pd.Series(False, index=df.index, dtype=bool)
        return known, values
    hold = MODE_HOLD_SECONDS if hold_seconds is None else float(hold_seconds)
    if isinstance(df.index, pd.DatetimeIndex):
        t = pd.Series((df.index - df.index[0]).total_seconds().astype("float64"), index=df.index)
    else:
        t = pd.Series(np.arange(len(df), dtype="float64") * max(poll_seconds, 1.0), index=df.index)
    observed = num.notna() | has_text
    last_t = t.where(observed).ffill()
    known = (last_t.notna() & ((t - last_t) <= hold)).fillna(False).astype(bool)
    carried = values.ffill()
    return known, carried


def control_loop_mode_state(
    df: pd.DataFrame,
    *,
    poll_seconds: float = 300.0,
    hold_seconds: float | None = None,
) -> tuple[pd.Series, pd.Series] | None:
    """(known, on) of ``operating_mode_status`` for the control-loop gate (#1922), or None when the mode is not bound."""
    if "operating_mode_status" not in df.columns:
        return None
    num = pd.to_numeric(df["operating_mode_status"], errors="coerce")
    if not num.notna().any():
        return None
    state = held_input_state(
        df, "operating_mode_status", poll_seconds=poll_seconds, hold_seconds=hold_seconds, bound_when_all_null=False
    )
    if state is None:
        return None
    known, carried = state
    on = (pd.to_numeric(carried, errors="coerce").ffill() > MODE_ON_MIN).fillna(False).astype(bool)
    return known, on & known


def _first_present_on(
    df: pd.DataFrame,
    roles: tuple[str, ...],
    *,
    threshold: float = FAN_ON_MIN,
) -> tuple[pd.Series | None, str | None]:
    for role in roles:
        if role in df.columns and df[role].notna().any():
            return _series_on(df[role], threshold=threshold), role
    return None, None


def resolve_fan_running(df: pd.DataFrame, *, command_fallback: bool = True) -> tuple[pd.Series, str]:
    """Prefer proof/status over command. Returns (mask, source_role_or_note)."""
    mask, role = _first_present_on(df, FAN_PROOF_ROLES, threshold=FAN_ON_MIN)
    if mask is not None and role is not None:
        if role == "supply_fan_operating_status" and command_fallback and "supply_fan_command" in df.columns:
            # #1916: the shared fan-on rule is per SAMPLE: the status where there is one, else the command where there is
            # one, else unknown (not on, not assessed). A status column with gaps used to read every gap as off.
            cmd = norm_cmd(df["supply_fan_command"], representation="fraction")
            fill = pd.to_numeric(df[role], errors="coerce").isna() & cmd.notna()
            mask = mask.where(~fill, cmd > FAN_ON_MIN)
        return mask.fillna(False), role
    if command_fallback:
        mask, role = _first_present_on(df, FAN_CMD_FALLBACK, threshold=FAN_ON_MIN)
        if mask is not None and role is not None:
            return mask.fillna(False), f"{role} (cmd fallback)"
    # VAV airflow proxy
    if "discharge_air_volume_flow_rate" in df.columns and df["discharge_air_volume_flow_rate"].notna().any():
        threshold = VAV_AIRFLOW_PROOF_LPS  # airflow is L/s
        flow = pd.to_numeric(df["discharge_air_volume_flow_rate"], errors="coerce").fillna(0)
        return (flow > threshold), "discharge_air_volume_flow_rate"
    return pd.Series(True, index=df.index), "ungated_no_proof_roles"


def resolve_hydronic_running(df: pd.DataFrame, *, command_fallback: bool = True) -> tuple[pd.Series, str]:
    mask, role = _first_present_on(df, PUMP_PROOF_ROLES, threshold=0.05)
    if mask is not None and role is not None:
        # chilled_water_pump_command in proof list — treat like speed/cmd
        return mask.fillna(False), role
    if command_fallback:
        mask, role = _first_present_on(df, PUMP_CMD_FALLBACK)
        if mask is not None and role is not None:
            return mask.fillna(False), f"{role} (cmd fallback)"
    return pd.Series(False, index=df.index), "missing_proof_roles"


def resolve_compressor_running(df: pd.DataFrame, *, command_fallback: bool = True) -> tuple[pd.Series, str]:
    for role in COMPRESSOR_ROLES:
        if role in df.columns and df[role].notna().any():
            if role == "supply_fan_command" and not command_fallback:
                continue
            return _series_on(df[role]).fillna(False), role
    return pd.Series(True, index=df.index), "ungated_no_proof_roles"


def resolve_equipment_energized(df: pd.DataFrame, *, command_fallback: bool = True) -> tuple[pd.Series, str]:
    """Prefer fan proof, else plant pump/hydronic, else compressor — for mixed-kind rules."""
    fan, src = resolve_fan_running(df, command_fallback=command_fallback)
    if not src.startswith("ungated") and not src.startswith("missing_proof"):
        return fan, src
    pump, src = resolve_hydronic_running(df, command_fallback=command_fallback)
    if not src.startswith("ungated") and not src.startswith("missing_proof"):
        return pump, src
    comp, src = resolve_compressor_running(df, command_fallback=command_fallback)
    if not src.startswith("ungated") and not src.startswith("missing_proof"):
        return comp, src
    return pd.Series(True, index=df.index), "ungated_no_proof_roles"


def resolve_conditional(
    df: pd.DataFrame,
    rule_id: str,
    params: dict | None = None,
) -> tuple[pd.Series, str]:
    """Point/context-aware gates for CONDITIONAL rules."""
    params = params or {}
    if rule_id in ZONE_OCCUPIED_RULES:
        # Comfort band only. Unoccupied setback is VAV-2; do not also require fan/flow.
        from open_fdd.rules.cookbook_catalog import vav1_occupied_mask

        return vav1_occupied_mask(df, params)
    if rule_id == "DMP-1":
        fan, src = resolve_fan_running(df)
        if "outdoor_air_intake_damper_position_command" in df.columns:
            cmd = norm_cmd(df["outdoor_air_intake_damper_position_command"]).fillna(0) > 0.01
            return (fan | cmd).fillna(False), f"damper_or_{src}"
        return fan, src
    if rule_id == "VLV-1":
        # Leakage detection already requires a closed valve in the rule compute.
        # Gate only on fan proof — the old (valve>0.01)|(valve<=0.05) cover was a tautology.
        fan, src = resolve_fan_running(df)
        return fan, f"fan_{src}"
    if rule_id == "AHU-DUCTHI":
        # #2001: the shared fan gate (status above FAN_ON_MIN, else command above it) wherever the fan state is known, per
        # sample, as the SQL ``fan_on``. The live duct static pressure stands in only where NEITHER fan point has a sample
        # (the SQL ``fan_on IS NULL`` branch); it never overrides a proven-off fan (frozen overnight static).
        fan, src = resolve_fan_running(df)
        default_thr = 49.768  # Pa
        try:
            thr = float(params.get("pressure_on_min", default_thr) or default_thr)
        except (TypeError, ValueError):
            thr = default_thr
        if "discharge_air_static_pressure" in df.columns and df["discharge_air_static_pressure"].notna().any():
            press = pd.to_numeric(df["discharge_air_static_pressure"], errors="coerce").fillna(0).abs() > thr
            if src.startswith("ungated"):
                return press.fillna(False), "duct_static_pressure"
            known = pd.Series(False, index=df.index)
            for role in ("supply_fan_operating_status", "supply_fan_command"):
                if role in df.columns:
                    known |= pd.to_numeric(df[role], errors="coerce").notna()
            return fan.where(known, press).fillna(False).astype(bool), f"fan_else_duct_static:{src}"
        return fan, src
    if rule_id == "SV-FLATLINE":
        # Prefer energized periods (fan → pump) to reduce off-period stuck false positives.
        return resolve_equipment_energized(df)
    return pd.Series(True, index=df.index), "conditional_default"


def apply_startup_delay(active: pd.Series, poll_seconds: float, delay_seconds: float) -> pd.Series:
    """Require continuous run for delay_seconds before samples count as active."""
    if delay_seconds <= 0:
        return active.fillna(False)
    rows = max(1, int(np.ceil(delay_seconds / max(poll_seconds, 1.0))))
    on = active.fillna(False).astype(bool)
    groups = (on != on.shift()).cumsum()
    streak = on.groupby(groups).cumcount() + 1
    return on & (streak >= rows)


def resolve_operational_mask(
    df: pd.DataFrame,
    rule_id: str,
    *,
    poll_seconds: float,
    params: dict | None = None,
    gate_enabled: bool = True,
) -> tuple[pd.Series, dict]:
    """
    Return (active_mask, meta).

    When gate_enabled is False or kind is always → all True.
    When no proof roles exist → ungated (all True) with meta note (cannot prove off).
    """
    params = params or {}
    spec = RULE_GATES.get(rule_id, GateSpec("always"))
    meta: dict = {
        "gate_kind": spec.kind,
        "gate_applied": False,
        "gate_source": "always",
        "active_sample_count": int(len(df)),
        "active_coverage_pct": 100.0,
    }

    require = bool(int(float(params.get("require_operational_gate", 1 if spec.kind != "always" else 0))))
    if not gate_enabled or spec.kind == "always" or not require:
        active = pd.Series(True, index=df.index)
        meta["gate_source"] = "disabled" if not gate_enabled or not require else "always"
        return active, meta

    if spec.kind == "fan_running":
        active, src = resolve_fan_running(df, command_fallback=spec.command_fallback_allowed)
    elif spec.kind == "hydronic_flow":
        active, src = resolve_hydronic_running(df, command_fallback=spec.command_fallback_allowed)
    elif spec.kind == "compressor":
        active, src = resolve_compressor_running(df, command_fallback=spec.command_fallback_allowed)
    elif spec.kind == "equipment_energized":
        active, src = resolve_equipment_energized(df, command_fallback=spec.command_fallback_allowed)
    elif spec.kind == "control_loop":
        active, src = resolve_fan_running(df, command_fallback=spec.command_fallback_allowed)
        state = control_loop_mode_state(
            df, poll_seconds=poll_seconds, hold_seconds=float(params.get("mode_hold_seconds", MODE_HOLD_SECONDS))
        )
        if state is not None:
            # #1922: unknown mode (past the hold bound) is not assessable, not off and not on
            active = active & state[1]
            src = f"{src}+operating_mode_status"
    elif spec.kind == "conditional":
        active, src = resolve_conditional(df, rule_id, params=params)
    else:
        active, src = pd.Series(True, index=df.index), "always"

    if src.startswith("ungated"):
        meta["gate_source"] = src
        return pd.Series(True, index=df.index), meta
    if src.startswith("missing_proof"):
        meta["gate_source"] = src
        meta["missing_proof"] = True
        meta["active_sample_count"] = 0
        meta["active_coverage_pct"] = 0.0
        return pd.Series(False, index=df.index), meta

    delay = float(params.get("startup_delay_min", spec.startup_delay_seconds / 60.0)) * 60.0
    active = apply_startup_delay(active, poll_seconds, delay)
    n_active = int(active.sum())
    cov = 100.0 * n_active / max(len(df), 1)
    meta.update(
        {
            "gate_applied": True,
            "gate_source": src,
            "active_sample_count": n_active,
            "active_coverage_pct": round(cov, 1),
            "startup_delay_seconds": delay,
        }
    )
    return active.fillna(False), meta


def should_skip_equipment_off(meta: dict, params: dict | None = None, spec: GateSpec | None = None) -> bool:
    """True when gate applied but active coverage is below the configured minimum."""
    params = params or {}
    if not meta.get("gate_applied"):
        return False
    min_cov = float(
        params.get(
            "minimum_active_coverage_pct",
            (spec.minimum_active_coverage_pct if spec else 5.0),
        )
    )
    if int(meta.get("active_sample_count", 0)) == 0:
        return True
    # Honor the user/catalog value directly (default 5% = essentially-off floor).
    return float(meta.get("active_coverage_pct", 100)) < min_cov
