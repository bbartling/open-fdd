"""Pandas textbook contract: visible fault equations; plumbing via engine gates.

SQL twins use named fragments for run proof, startup holdoff, confirmation, and output.
Rule functions here expose only mechanical fault logic (see docs/rules/textbook-sql-fragment-library.md).
"""
from __future__ import annotations

import pandas as pd

from open_fdd.rules.cookbook_catalog import FAN_ON_MIN, _fan, norm_cmd


def fault_econ1_stuck_closed(d: pd.DataFrame, oat_min: float) -> pd.Series:
    """Economizer stuck closed: favorable outdoor air with damper commanded closed."""
    econ = norm_cmd(d["outdoor_air_intake_damper_position_command"]).fillna(0)
    return (
        d["outdoor_air_intake_damper_position_command"].notna()
        & d["outdoor_air_intake_temperature"].notna()
        & (econ < 0.05)
        & (d["outdoor_air_intake_temperature"] > oat_min)
    )


def fault_fc7_sat_low_heating(d: pd.DataFrame, sat_err: float, htg_full: float) -> pd.Series:
    """Discharge SAT below setpoint while heating valve is fully open."""
    htg = norm_cmd(d["heating_valve_position_command"]).fillna(0)
    return (
        d["discharge_air_temperature"].notna()
        & d["discharge_air_temperature_setpoint"].notna()
        & (d["discharge_air_temperature"] < d["discharge_air_temperature_setpoint"] - sat_err)
        & (htg >= htg_full)
    )


def fault_chw1_low_dt(d: pd.DataFrame, min_dt: float) -> pd.Series:
    """Chilled-water delta-T below minimum while plant is operating."""
    dt = d["return_chilled_water_temperature"] - d["supply_chilled_water_temperature"]
    return (
        d["supply_chilled_water_temperature"].notna()
        & d["return_chilled_water_temperature"].notna()
        & (dt < min_dt)
    )


def econ1_with_fan_gate(d: pd.DataFrame, oat_min: float) -> pd.Series:
    """ECON-1 assessed samples: fan on and stuck-closed fault equation."""
    fan = _fan(d)
    return (fan > FAN_ON_MIN) & fault_econ1_stuck_closed(d, oat_min)
