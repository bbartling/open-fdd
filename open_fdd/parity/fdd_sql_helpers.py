"""Pure-Python twins of ``sql/fdd/postgres/postgres_helpers.sql`` (same semantics as ``nf-app/hooks/lib/engines.js``).

Used by the DataFusion parity adapter (UDF registration) and kept aligned with DuckDB macros and Postgres functions.
"""
from __future__ import annotations

import math
import re
from typing import Any

_QUANTITY: dict[str, str] = {
    **{r: "absolute_temperature" for r in (
        "air_handling_unit_discharge_air_temperature", "return_chilled_water_temperature",
        "supply_chilled_water_temperature_setpoint", "supply_chilled_water_temperature",
        "cooling_coil_inlet_air_temperature", "cooling_coil_outlet_air_temperature",
        "zone_cooling_air_temperature_setpoint", "return_condenser_water_temperature",
        "supply_condenser_water_temperature", "heating_coil_inlet_air_temperature",
        "heating_coil_outlet_air_temperature", "zone_heating_air_temperature_setpoint",
        "return_hot_water_temperature", "supply_hot_water_temperature", "mixed_air_temperature",
        "outdoor_air_intake_temperature", "preheat_heating_coil_outlet_air_temperature",
        "return_air_temperature", "discharge_air_temperature", "discharge_air_temperature_setpoint",
        "terminal_unit_discharge_air_temperature", "terminal_unit_inlet_air_temperature",
        "weather_service_air_dew_point_temperature", "weather_service_air_temperature",
        "weather_service_air_wet_bulb_temperature", "zone_air_temperature_setpoint", "zone_air_temperature",
    )},
    **{r: "relative_humidity" for r in (
        "mixed_air_relative_humidity", "outdoor_air_intake_relative_humidity", "return_air_relative_humidity",
        "discharge_air_relative_humidity", "weather_service_air_relative_humidity", "zone_air_relative_humidity",
    )},
    **{r: "air_pressure" for r in (
        "chilled_water_pressure_delta", "chilled_water_pressure_delta_setpoint",
        "discharge_air_static_pressure", "discharge_air_static_pressure_setpoint",
    )},
    **{r: "volume_flow" for r in (
        "chilled_water_volume_flow_rate", "discharge_air_volume_flow_rate_minimum",
        "terminal_unit_discharge_air_total_volume_flow_rate", "discharge_air_volume_flow_rate_setpoint",
        "discharge_air_volume_flow_rate",
    )},
    **{r: "power" for r in ("chiller_electric_power", "electric_power")},
    "electric_energy": "energy",
    "chiller_electric_current": "electric_current",
    "zone_air_co2": "concentration",
    **{r: "count" for r in (
        "chilled_water_reset_request_count", "hot_water_reset_request_count",
        "discharge_air_static_pressure_reset_request_count",
    )},
}

_TRY_DOUBLE_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_TRY_DOUBLE_INF_RE = re.compile(r"^[+-]?(inf|infinity)$", re.IGNORECASE)


def norm_unit(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"[^a-zA-Z0-9]", "", str(value)).lower()


def try_double(value: Any) -> float | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if _TRY_DOUBLE_RE.fullmatch(s):
        x = float(s)
        return x if math.isfinite(x) else None
    if _TRY_DOUBLE_INF_RE.fullmatch(s):
        return -math.inf if s.startswith("-") else math.inf
    return None


def quantity_for_sql_role(role: Any) -> str | None:
    if role is None:
        return None
    key = str(role).strip()
    return _QUANTITY.get(key)


def unit_declares_quantity(unit: Any, quantity: Any) -> bool:
    if unit is None or str(unit).strip() == "":
        return False
    if quantity is None:
        return False
    n = norm_unit(unit)
    u = str(unit)
    q = str(quantity)
    if q == "absolute_temperature":
        return n in ("c", "degc", "celsius")
    if q == "relative_humidity":
        return n in ("pct", "percent", "percent0100", "rh", "percentrelativehumidity", "percentrh") or "%" in u
    if q == "air_pressure":
        return n in ("pa", "pascal")
    if q == "volume_flow":
        return n in ("ls", "lpersec", "lsec")
    if q == "power":
        return n == "kw"
    if q == "energy":
        return n == "kwh"
    if q == "electric_current":
        return n == "a"
    if q == "concentration":
        return n == "ppm"
    if q == "count":
        return n == "count"
    return False


def is_expected_constant_sql_role(role: Any) -> bool:
    if role is None or str(role).strip() == "":
        return False
    n = norm_unit(role)
    return (
        n.endswith("sp")
        or "setpoint" in n
        or "status" in n
        or n.endswith("cmd")
        or "command" in n
        or n == "occmode"
        or "occupancy_status" in n
        or "occupancy" in n
        or n == "loopenabled"
    )


def sweep_assessable_sql_role(role: Any, unit: Any) -> bool:
    if is_expected_constant_sql_role(role):
        return False
    qty = quantity_for_sql_role(role)
    if qty is None:
        return False
    return unit_declares_quantity(unit, qty)


def mask_sweep_val(role: Any, unit: Any, val: Any) -> float | None:
    if not sweep_assessable_sql_role(role, unit):
        return None
    if val is None:
        return None
    x = float(val)
    return None if math.isnan(x) else x
