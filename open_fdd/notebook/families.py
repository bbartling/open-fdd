"""Fault-rule family slugs used by parity and engineering notebook generators."""
from __future__ import annotations

import re

FAMILIES: dict[str, tuple[str, str]] = {
    "sensor-validation": ("Sensor validation", "Range, flatline, spike, rate, stale data, copied and clipped signals, mixing envelope, missing zone sensor."),
    "ahu-air-side": ("AHU air side", "ASHRAE Guideline 36 fault conditions FC1 to FC15, supply air, duct static, coils, valves, filters and reset advisories."),
    "ahu-economizer": ("AHU economizer and outdoor air", "Economizer, outdoor-air fraction, damper leakage and mechanical cooling in cool weather."),
    "vav": ("VAV terminal units", "Zone comfort, night setback, reheat, damper, airflow and parent-AHU checks of VAV boxes."),
    "fcu": ("Fan coil units", "Coil delivery, passing valves, damper feedback, CO2 ventilation, deadband and mode cycling of fan coils."),
    "central-plant": ("Central plant", "Chilled water, condenser water and cooling tower, hot water and trim-and-respond advisories, heat pump."),
    "operation": ("Schedules, cycling and hunting", "Unoccupied and always-on runtime, short cycling, control-output hunting."),
    "weather-utility-metrics": ("Weather, utility and summary metrics", "Outdoor temperature checks, BAS vs utility energy, and the zone and fan summary metrics."),
}

EXACT: dict[str, str] = {
    "FCU-SENSOR-NULL": "sensor-validation",
    "CMD-1": "ahu-air-side",
    "COIL-PERF": "ahu-air-side",
    "FILTER-LOAD": "ahu-air-side",
    "VLV-1": "ahu-air-side",
    "RESET-1": "ahu-air-side",
    "TRIM-1": "ahu-air-side",
    "OA-1": "ahu-economizer",
    "DMP-1": "ahu-economizer",
    "MECH-OAT-1": "ahu-economizer",
    "TRIM-3": "central-plant",
    "TRIM-4": "central-plant",
    "HP-1": "central-plant",
    "SHORT-CYCLE": "operation",
    "PID-HUNT-1": "operation",
    "WX-1": "weather-utility-metrics",
    "OAT-METEO": "weather-utility-metrics",
    "AVG-ZONE-TEMP": "weather-utility-metrics",
    "FAN-RUNTIME-HOURS": "weather-utility-metrics",
    "FAULT-ELAPSED-HOURS": "weather-utility-metrics",
    "ZONE-COMFORT-PCT": "weather-utility-metrics",
}

PREFIX: list[tuple[str, str]] = [
    (r"SV-", "sensor-validation"),
    (r"XS-", "sensor-validation"),
    (r"FCU-", "fcu"),
    (r"FC\d", "ahu-air-side"),
    (r"AHU-", "ahu-air-side"),
    (r"ECON-", "ahu-economizer"),
    (r"VAV-", "vav"),
    (r"ZONE-(CO2|RH|TEMP)", "vav"),
    (r"CHW-", "central-plant"),
    (r"CW-", "central-plant"),
    (r"HW-", "central-plant"),
    (r"SCHED-", "operation"),
    (r"UTIL-", "weather-utility-metrics"),
]

FAMILY_TO_ENGINEERING_DIR: dict[str, tuple[str, str]] = {
    "sensor-validation": ("fault_detection", "sensor_validation"),
    "ahu-air-side": ("fault_detection", "air_handling"),
    "ahu-economizer": ("fault_detection", "economizers"),
    "vav": ("fault_detection", "vav"),
    "fcu": ("fault_detection", "fan_coils"),
    "central-plant": ("fault_detection", "central_plant"),
    "operation": ("fault_detection", "scheduling"),
    "weather-utility-metrics": ("fault_detection", "utility"),
}


def family_of(rule_id: str) -> str:
    if rule_id in EXACT:
        return EXACT[rule_id]
    for pat, fam in PREFIX:
        if re.match(pat, rule_id):
            return fam
    raise KeyError(f"rule {rule_id!r} is in no notebook family")
