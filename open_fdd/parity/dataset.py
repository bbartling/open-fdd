"""Deterministic SI parity datasets: ``generate(seed, equips, days, profile)``.

The ``basic`` profile is frozen by content hash in ``tests/parity/test_frozen_datasets.py`` (the data the in-repo parity
suite has always used); ``tests/parity/test_generator_equivalence.py`` runs both generators and asserts the rows are
identical. The ``inject`` profile is ``basic`` plus short windows that make the rules ``basic`` never trips fire (``_apply_inject``;
4 units, 2 days at least). The ``edge`` profile is ``basic`` plus input-handling stress: null runs, a long gap, timestamp jitter,
duplicate rows, out-of-order rows, a DST-transition week and planted faults with known windows.

Only the standard library is used here. Every value is SI (degC, Pa, L/s, kW, ...); fractions are 0-1, statuses
0/1 and humidity is %RH, as declared by the input contract (``role_scales.json``).

Seeds: seed 0 is the data the JS generator produces (its only "seed" is a hash of each column name). Other seeds salt
that hash (and, for ``basic``, move the series start by whole weeks), so they are different but structurally identical datasets. The
known-difference list is validated on seed 0 only.

Every unit has every role, so that every rule runs on every unit: an air handler here also has a terminal box's reheat valve. A
site binds only the roles its equipment has, so hours can differ: COIL-PERF does not judge while a reheat valve is open.
"""
from __future__ import annotations

import hashlib
import json
import math
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import cached_property
from pathlib import Path
from typing import Any, Iterable, Iterator

from open_fdd.parity._fdlibm import sin as _sin  # V8's sin, bit for bit (math.sin differs by 1 ulp on some inputs)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

#: Bump when ``generate`` changes its output for any (profile, seed, equips, days). Published hashes are per version.
GENERATOR_VERSION = 18

PROFILES = ("basic", "edge", "inject")
EDGE_FEATURES = ("nulls", "planted", "gap", "jitter", "duplicates", "out_of_order")
SITE_ID = "site-1"
STEP_SECONDS = 300

# Healthy duct-static trim loop (#1989).
_DUCT_SP_NOM = 323.452          # nominal setpoint (Pa), below TRIM-1 ``duct_hi`` default
_DUCT_SP_TRIM_PER_REQ = 6.221   # setpoint decrease per reset-request count unit (Pa)
_DUCT_HI_DEFAULT = 335.934      # TRIM-1 tuning default ``duct_hi`` (Pa)
_DUCT_HI_CAP_MARGIN = 12.442    # cap measured static to ``duct_hi`` minus this when req ≤ 1 (Pa)
_DUCT_STATIC_TRACK = 4.9884     # tracking ripple when capped (Pa)
_DUCT_STATIC_TRIM_RIPPLE = 24.884  # ripple while boxes are requesting trim (Pa)

# ---- the input contract's scales (mirror of the constants in synthetic_dataset.js) ------------------------------------
_STATUS = frozenset(["supply_fan_operating_status", "pump_operating_status", "chilled_water_pump_operating_status", "chiller_operating_status", "compressor_operating_status", "cooling_operating_mode_status",
                     "operating_mode_status", "air_handling_unit_load_satisfied_status", "zone_load_satisfied_status",
                     "boiler_operating_status", "operating_status"])
_BOOLEAN_CMD = frozenset(["supply_fan_command", "chilled_water_pump_command", "condenser_water_pump_command", "return_fan_command", "chiller_command", "cooling_tower_fan_command"])
_PERCENT = frozenset(["damper_position_command", "damper_position", "outdoor_air_intake_damper_position_command", "cooling_valve_position_command", "heating_valve_position_command",
                      "terminal_unit_heating_valve_position_command", "supply_fan_speed_command"])
_HUMIDITY = frozenset(["outdoor_air_intake_relative_humidity", "return_air_relative_humidity", "zone_air_relative_humidity", "mixed_air_relative_humidity", "discharge_air_relative_humidity"])

_SENSOR_UNITS = [("outdoor_air_intake_temperature", "°C"), ("mixed_air_temperature", "°C"), ("zone_air_temperature", "°C"), ("return_air_temperature", "°C"), ("discharge_air_temperature", "°C"),
                 ("supply_chilled_water_temperature", "°C"), ("return_chilled_water_temperature", "°C"), ("supply_hot_water_temperature", "°C"), ("return_hot_water_temperature", "°C"),
                 ("outdoor_air_intake_relative_humidity", "%"), ("return_air_relative_humidity", "%"), ("zone_air_relative_humidity", "%"), ("mixed_air_relative_humidity", "%"), ("discharge_air_relative_humidity", "%"), ("discharge_air_static_pressure", "Pa")]
_PLANT_SENSOR_UNITS = [("chilled_water_volume_flow_rate", "L/s"), ("chilled_water_pressure_delta", "Pa"), ("supply_condenser_water_temperature", "°C"), ("return_condenser_water_temperature", "°C"),
                       ("chiller_electric_power", "kW")]

_SCALE_UNIT = {"DEG_C": "°C", "PA": "Pa", "L-PER-SEC": "L/s", "KiloW": "kW", "KiloW-HR": "kWh", "A": "A",
               "PPM": "ppm", "NUM": "count", "PERCENT_RH": "%", "PERCENT": "%", "boolean": "bool", "enumeration": "text",
               "si:degC": "°C", "si:Pa": "Pa", "si:L/s": "L/s", "si:kW": "kW", "si:kWh": "kWh", "si:A": "A",
               "si:ppm": "ppm", "si:count": "count", "percent_rh": "%", "fraction": "fraction"}


def _load(name: str) -> Any:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def history_columns() -> list[dict]:
    """The SQL input contract's history columns (without equipment_id / timestamp_utc): ``{name, type}``."""
    return [dict(c) for c in _load("parity_contract.json")["history_columns"]]


def role_map() -> dict[str, str]:
    """SQL history column -> Haystack role the pandas rules read (``role_map.json`` plus the weather roles)."""
    return {**_load("role_map.json"), "weather_service_air_temperature": "weather_service_air_temperature", "weather_service_air_dew_point_temperature": "weather_service_air_dew_point_temperature",
            "weather_service_air_wet_bulb_temperature": "weather_service_air_wet_bulb_temperature"}


# ---- the signal model (a line-by-line port of synthetic_dataset.js) -------------------------------------------------

def _js_round(x: float) -> float:
    """JavaScript ``Math.round`` (half up), unlike Python's banker's rounding."""
    f = math.floor(x)
    return float(f + 1 if x - f >= 0.5 else f)


def _wave(i: float, period: float, phase: float = 0.0) -> float:
    return _sin((2 * math.pi * i) / period + phase)


def _square(i: int, period: int, duty: float = 0.5) -> int:
    return 1 if (i % period) / period < duty else 0


def _healthy_ahu_signed_load(i: int) -> float:
    """Sick-unit load wave (#1969): positive = cooling, negative = heating."""
    return _wave(i, 220, 0)


def _healthy_occupied_valves(i: int) -> tuple[float, float]:
    """Release valve waves with #1969 exclusivity: not both above 5 % at once."""
    clg = 40 * abs(_wave(i, 220))
    htg = 30 * max(0.0, _wave(i, 260, 3))
    if clg > 5:
        htg = 0.0
    elif htg > 5:
        clg = 0.0
    return clg, htg


def _hash_code(s: str, salt: int) -> int:
    h = (7 + 1009 * salt) % 100003
    for ch in s:
        h = (h * 31 + ord(ch)) % 100003
    return h


class _Signals:
    """Value of history column ``col`` for equipment index ``e`` at step ``i`` (hour-of-day h, occupied flag occ)."""

    def __init__(self, salt: int):
        self.salt = salt
        self._hash: dict[str, int] = {}

    def _seed(self, col: str) -> int:
        v = self._hash.get(col)
        if v is None:
            v = self._hash[col] = _hash_code(col, self.salt)
        return v

    def signal(self, col, e, i, h, occ, step):
        if col == "operating_status":
            # the resolved run proof (#1608): every fourth unit (index 3 mod 4) has NO proof bound (NULL: gated rules are
            # SKIPPED no_run_proof); index 2 mod 4 is fed by unit 0 (its proof is that unit's fan status, like a VAV fed by
            # an AHU); every other unit proves itself by its own fan status
            if e % 4 == 3:
                return None
            return self.signal("supply_fan_operating_status", 0 if e % 4 == 2 else e, i, h, occ, step)
        v = self.base(col, e, i, h, occ, step)
        if e != 1 or v is None:
            return v
        d = i % 288
        if 100 <= d < 180:
            if col == "supply_fan_command":
                return 1
            if col == "supply_fan_speed_command":
                return 100
            if col == "mixed_air_temperature":
                return v - 8.333333333333
            if col in ("heating_valve_position_command", "heating_valve_position"):
                return 100
            if col in ("cooling_valve_position_command", "cooling_valve_position"):
                return 0
            if col == "discharge_air_temperature":
                return v - 6.666666666667
            if col == "return_chilled_water_temperature":
                return self.base("supply_chilled_water_temperature", e, i, h, occ, step) + 0.555555555556
            if col in ("chilled_water_pump_operating_status", "pump_operating_status", "chilled_water_pump_command"):
                return 1
            if col == "discharge_air_static_pressure":
                return 124.42
        if 200 <= d < 260:
            if col in ("outdoor_air_intake_damper_position_command", "damper_position", "damper_position_command"):
                return 0
            if col == "mixed_air_temperature":
                return self.base("outdoor_air_intake_temperature", e, i, h, occ, step) + 0.111111111111
            if col == "supply_fan_command":
                return 1
            if col == "supply_fan_speed_command":
                return 80
            if col == "discharge_air_temperature":
                return 21.111111111111
            if col == "discharge_air_temperature_setpoint":
                return 12.777777777778
        return v

    def base(self, col, e, i, h, occ, step):
        v = self.percent(col, e, i, h, occ, step)
        if v is None:
            return None
        if col in _BOOLEAN_CMD:
            return 1 if v >= 50 else 0
        return v

    def percent(self, col, e, i, h, occ, step):  # noqa: C901 - one flat table, like the JS switch
        sick = e == 1
        seed = self._seed(col)
        w = _wave
        oa = 8.888888888889 + 13.333333333333 * w(h, 24, -2.2) + 1.111111111111 * w(i, 17)
        if col == "outdoor_air_intake_temperature": return oa
        if col == "weather_service_air_temperature": return None if e == 0 else oa + (5 if 120 < i % 288 < 200 else 0.222222222222)
        if col == "weather_service_air_dew_point_temperature": return None if e == 0 else oa - 6.666666666667
        if col == "weather_service_air_wet_bulb_temperature": return oa - 2.777777777778
        if col == "outdoor_air_intake_relative_humidity": return 55 + 30 * w(h, 24, 1)
        if col == "return_air_temperature": return 22.222222222222 + 0.444444444444 * w(i, 40)
        if col == "zone_air_temperature":
            if sick:
                return 22.222222222222 + 3.888888888889 * w(i, 150) + (0 if occ else -3.333333333333)
            return 22.222222222222 + 0.833333333333 * w(i, 60)
        if col == "zone_air_temperature_setpoint": return 22.222222222222 if occ else 18.888888888889
        if col == "zone_cooling_air_temperature_setpoint": return 23.888888888889
        if col == "zone_heating_air_temperature_setpoint": return 20.555555555556
        if col == "mixed_air_temperature":
            return (0.3 * oa + 0.7 * (22.222222222222 + 0.444444444444 * w(i, 40))
                    + (3.333333333333 * _square(i, 90, 0.3) if sick else 0))
        if col == "discharge_air_temperature":
            if sick:
                return 12.777777777778 + 5.555555555556 * w(i, 70) + 2.222222222222 * w(i, 7)
            return 12.777777777778 + 0.666666666667 * w(i, 50)
        if col == "discharge_air_temperature_setpoint": return 12.777777777778 if occ else 15.555555555556
        if col == "air_handling_unit_discharge_air_temperature": return 12.777777777778 + 0.555555555556 * w(i, 55)
        if col == "preheat_heating_coil_outlet_air_temperature": return 10 + 2.777777777778 * w(i, 90)
        if col == "supply_fan_command":
            if not occ: return 0
            return 80 if sick else 65 + 20 * w(i, 120)
        if col == "supply_fan_speed_command":
            if not occ: return 0
            return 80 if sick else 65 + 20 * w(i, 120)
        if col == "occupancy_status":
            return 1 if occ else 0
        if col == "zone_satisfied_fraction":
            return None  # site aggregate: the hook and parity oracle derive it, never a point
        if col == "supply_fan_operating_status":
            d = i % 288
            if not occ:
                return 1 if sick and 40 < d < 70 else 0
            return 0 if sick and 130 < d < 190 else 1
        if col in ("damper_position_command", "damper_position", "outdoor_air_intake_damper_position_command",
                   "outdoor_air_intake_damper_position"):
            if not occ:
                return 0
            if sick:
                return 10
            cmd = 20 + 70 * abs(w(i, 180)) if col == "damper_position_command" else None
            if col == "damper_position_command":
                return cmd
            if col == "damper_position":
                return 20 + 68 * abs(w(i, 180))
            oa_cmd = 15 + 80 * abs(w(i, 200))
            if col == "outdoor_air_intake_damper_position_command":
                return oa_cmd
            return oa_cmd  # feedback follows command (#1969, AHU-OA-DMP-POS)
        if col == "discharge_air_static_pressure_reset_request_count":
            return _js_round(3 * abs(w(i, 160)))
        if col == "discharge_air_static_pressure_setpoint":
            if sick:
                return 373.26
            req = _js_round(3 * abs(w(i, 160)))
            return _DUCT_SP_NOM - _DUCT_SP_TRIM_PER_REQ * req
        if col == "discharge_air_static_pressure":
            if sick:
                return 149.304 + 49.768 * w(i, 30)
            req = _js_round(3 * abs(w(i, 160)))
            sp = _DUCT_SP_NOM - _DUCT_SP_TRIM_PER_REQ * req
            if req <= 1:
                return min(sp + _DUCT_STATIC_TRACK * w(i, 45), _DUCT_HI_DEFAULT - _DUCT_HI_CAP_MARGIN)
            return sp + _DUCT_STATIC_TRIM_RIPPLE * abs(w(i, 45))
        if col in ("cooling_valve_position_command", "heating_valve_position_command"):
            load = _healthy_ahu_signed_load(i)
            if sick:
                if col == "cooling_valve_position_command":
                    return (30 + 60 * load) if load > 0 else 0
                if not occ:
                    return 25 if load <= 0 else 0
                return 30 * max(0, -load)
            if col == "cooling_valve_position_command":
                return _healthy_occupied_valves(i)[0] if occ else 0
            return _healthy_occupied_valves(i)[1] if occ else 0
        if col == "heating_valve_position":
            return self.percent("heating_valve_position_command", e, i, h, occ, step)
        if col == "cooling_valve_position":
            return self.percent("cooling_valve_position_command", e, i, h, occ, step)
        if col == "terminal_unit_heating_valve_position_command":
            return 70 * _square(i, 96, 0.5) if sick else 20 * max(0, w(i, 150))
        if col == "terminal_unit_inlet_air_temperature":
            # upstream duct air from the parent AHU (#2011): independent of box discharge
            return 12.777777777778 + 1.111111111111 * w(i, 70)
        if col == "terminal_unit_discharge_air_temperature":
            inlet = self.percent("terminal_unit_inlet_air_temperature", e, i, h, occ, step)
            reheat = self.percent("terminal_unit_heating_valve_position_command", e, i, h, occ, step) or 0
            # discharge = inlet + reheat rise (valve fraction) + sensor noise; shut valve leaves inlet + noise only (#1992, #2011)
            gain = 11.111111111111 * (reheat / 100.0) if reheat > 5 else 0.0
            return inlet + gain + 0.277777777778 * w(i, 67)
        if col == "terminal_unit_discharge_air_total_volume_flow_rate": return 424.7523 + 188.7788 * w(i, 100)
        if col == "discharge_air_volume_flow_rate":
            return 56.63364 + 14.15841 * w(i, 90) if sick else 117.98675 + 37.75576 * w(i, 130)
        if col == "discharge_air_volume_flow_rate_minimum": return 70.79205
        # #1999: an optional AHU role, unbound in the standard datasets (ECON-4 and OA-1 use their defaults); test_oa_min_role.py binds it
        if col == "outdoor_air_intake_minimum": return None
        if col == "zone_air_co2": return 450 + 300 * abs(w(i, 140)) + (100 if occ else 0)
        if col == "cooling_coil_inlet_air_temperature": return 15.555555555556 + 1.666666666667 * w(i, 50)
        if col == "cooling_coil_outlet_air_temperature":
            # a cooling valve at or under the FC14 inactive ceiling (10 %) leaves the air as it came (inlet plus small sensor
            # noise, well under the FC14 tolerance); an open one cools it (#1914: the coil used to sit 2.8 K below the inlet with the valve shut)
            if (self.percent("cooling_valve_position_command", e, i, h, occ, step) or 0) > 10:
                return 12.777777777778 + 1.111111111111 * w(i, 50) + (2.222222222222 if sick else 0)
            return self.percent("cooling_coil_inlet_air_temperature", e, i, h, occ, step) + 0.277777777778 * w(i, 51)
        if col == "heating_coil_inlet_air_temperature": return 12.777777777778 + 1.666666666667 * w(i, 66)
        if col == "heating_coil_outlet_air_temperature":
            # a shut heating valve leaves the air as it came (inlet plus small sensor noise, well under the FC15 tolerance);
            # an open one warms it (#1955: the coil used to sit 11.1 K above the inlet with both valves shut)
            if (self.percent("heating_valve_position_command", e, i, h, occ, step) or 0) > 1:
                return 23.888888888889 + 2.222222222222 * w(i, 66)
            return self.percent("heating_coil_inlet_air_temperature", e, i, h, occ, step) + 0.277777777778 * w(i, 67)
        if col == "supply_chilled_water_temperature": return 6.666666666667 + 1.111111111111 * w(i, 95)
        if col == "return_chilled_water_temperature": return 11.111111111111 + 1.666666666667 * w(i, 95, 0.4)
        if col == "supply_chilled_water_temperature_setpoint": return 6.666666666667
        if col == "chilled_water_pressure_delta": return 68947.57 + 20684.271 * w(i, 85)
        if col == "chilled_water_pressure_delta_setpoint": return 75842.327
        if col == "chilled_water_volume_flow_rate": return 18.92706 + 7.570824 * w(i, 120)
        if col == "chilled_water_reset_request_count": return _js_round(4 * abs(w(i, 210)))
        if col == "supply_hot_water_temperature": return 65.555555555556 + 6.666666666667 * w(i, 130)
        if col == "return_hot_water_temperature": return 54.444444444444 + 4.444444444444 * w(i, 130, 0.3)
        if col == "hot_water_reset_request_count": return _js_round(3 * abs(w(i, 190)))
        if col == "supply_condenser_water_temperature": return None if e == 0 else 26.666666666667 + 2.222222222222 * w(i, 100)
        if col == "electric_power": return 40 + 15 * w(i, 288, 0.5)
        if col == "electric_energy": return (40 + 15 * w(i, 288, 0.5)) * step / 3600
        if col in ("chiller_electric_current", "chiller_electric_current"): return 80 + 30 * w(i, 100)
        if col == "chiller_electric_power": return 100 + 35 * w(i, 100)
        if col == "return_air_relative_humidity": return 45 + 5 * w(i, 80)
        if col == "zone_air_relative_humidity": return 48 + 8 * w(i, 120)
        if col == "mixed_air_relative_humidity": return 50 + 5 * w(i, 90)
        if col == "discharge_air_relative_humidity": return 70 + 5 * w(i, 60)
        if col in _STATUS:
            return _square(i + (seed % 50), 60 + (seed % 90), 0.5 + (0.2 if sick else 0)) * (1 if occ else 0.0)
        if col in _PERCENT or col in _BOOLEAN_CMD: return 50 + 45 * w(i, 60 + (seed % 120), seed)
        if col in _HUMIDITY: return 50 + 15 * w(i, 90 + (seed % 50), seed)
        return 50 + 20 * w(i, 97 + (seed % 60), seed % 7)


# ---- DST (America/Chicago) without a tz database ----------------------------------------------------------------------

def _nth_sunday(year: int, month: int, n: int) -> int:
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    return 1 + (6 - first.weekday()) % 7 + 7 * (n - 1)


def chicago_offset_hours(ts_ms: int) -> int:
    """UTC offset of America/Chicago at a UTC instant: -6 (CST) or -5 (CDT). US rule: DST runs from 02:00 local on
    the second Sunday of March (08:00 UTC) to 02:00 local on the first Sunday of November (07:00 UTC)."""
    year = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).year
    start = datetime(year, 3, _nth_sunday(year, 3, 2), 8, tzinfo=timezone.utc).timestamp() * 1000
    end = datetime(year, 11, _nth_sunday(year, 11, 1), 7, tzinfo=timezone.utc).timestamp() * 1000
    return -5 if start <= ts_ms < end else -6


# ---- deterministic PRNG for the edge profile (stable across Python versions) -----------------------------------------
_MASK = (1 << 64) - 1


class _Rng:
    """splitmix64, seeded from (seed, label)."""

    def __init__(self, seed: int, label: str):
        self.s = (seed * 0x9E3779B97F4A7C15 + zlib.crc32(label.encode("utf-8"))) & _MASK

    def next(self) -> int:
        self.s = (self.s + 0x9E3779B97F4A7C15) & _MASK
        z = self.s
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
        return z ^ (z >> 31)

    def below(self, n: int) -> int:
        return self.next() % n


def _ms(y: int, m: int, d: int) -> int:
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() * 1000)


# ---- the dataset ------------------------------------------------------------------------------------------------------

@dataclass
class Dataset:
    """SI long-format samples + Haystack model + role map. ``history`` is the engine-input (wide) form; ``samples()``
    yields the same data in long format."""

    seed: int
    equips: int
    days: int
    profile: str
    step_seconds: int
    history_columns: list[dict]
    history: list[dict]
    weather: list[dict]
    authorized_series: list[dict]
    series: list[dict]
    equipment: list[dict]
    utility_monthly: list[dict]
    utility_interval: list[dict]
    model: dict
    role_map: dict
    units: dict
    faults: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    #: the declared SV-STALE series (``generate(declared_series=True)``): ``{equipment_id, series_id, sensor_role, unit,
    #: window_start, window_end}`` with epoch-ms windows. Empty on the published profiles (the fallback path).
    sweep_series: list[dict] = field(default_factory=list)
    #: Role bindings for rules that need point identity (#1949). Empty list -> one distinct outdoor-air point per equipment.
    input_point: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.input_point:
            self.input_point = [
                {"equipment_id": e["equipment_id"], "role": "outdoor_air_intake_temperature", "point_id": f"oat-{e['equipment_id']}"}
                for e in self.equipment
            ]

    # -- views --------------------------------------------------------------------------------------------------------
    @cached_property
    def sensor_history(self) -> list[dict]:
        """One row per (series, history row): the per-sensor sweep input, derived from ``history`` and ``series``."""
        by_equip: dict[str, list[dict]] = {}
        for row in self.history:
            by_equip.setdefault(row["equipment_id"], []).append(row)
        out = []
        for s in self.series:
            for row in by_equip.get(s["equipment_id"], []):
                out.append({"equipment_id": s["equipment_id"], "series_id": s["series_id"], "sensor_role": s["role"],
                            "unit": s["unit"], "ts": row["ts"], "value": row.get(s["role"])})
        return out

    def first_row_ms(self) -> dict[str, int]:
        """Each equipment's actual first history timestamp (ms UTC). With the edge profile's +-60 s jitter a device's
        first row can sit BEFORE ``meta["t0_ms"]``; a harness must score from these, never from the nominal t0."""
        out: dict[str, int] = {}
        for row in self.history:
            e = row["equipment_id"]
            if e not in out or row["ts"] < out[e]:
                out[e] = row["ts"]
        return out

    def history_window_ms(self) -> tuple[int, int]:
        """``(from_ms, to_ms)`` covering every row of every device and the weather: from the earliest actual row (which
        may precede the nominal t0) to one step past the last one. What a harness passes as its load window."""
        ts = [r["ts"] for r in self.history] + [r["ts"] for r in self.weather]
        if not ts:
            t0 = int(self.meta.get("t0_ms", 0))
            return t0, t0 + int(self.meta.get("steps", 0)) * self.step_seconds * 1000
        return min(ts), max(ts) + self.step_seconds * 1000

    def samples(self) -> Iterator[tuple[str, str, int, float | str | None]]:
        """Long format: ``(equipment_id, column, ts_ms_utc, value)``, one per history cell, in row order."""
        names = [c["name"] for c in self.history_columns]
        for row in self.history:
            for n in names:
                yield row["equipment_id"], n, row["ts"], row.get(n)

    def to_core_rows(self, site_id: str = "parity") -> tuple[list[dict], list[tuple[str, str, int, float]]]:
        """The dataset as rows of the shared core schema: ``(points, samples)``.

        ``points`` = one ``fdd.point``-shaped dict per history cell that has data (``site_id``, ``point_key`` =
        ``"<equipment>/<column>"``, ``equipment_id``, ``role`` (the history column), ``kind`` numeric | bool | text,
        ``unit``) plus the role's ``scale``, and one extra point per sweep series (``point_key`` = its ``series_id``,
        ``series`` = True, ``role`` = the sensor role). ``unit`` is the unit the stored sample values are in: SI for an
        SI dataset, the native unit for ``to_imperial(ds)`` (so ``to_imperial(ds).to_core_rows()`` seeds a store that
        keeps native units and converts at read time); ``si_unit`` is always the SI unit of the role.
        ``samples`` = long ``(site_id, point_key, ts_ms_utc, value)`` for every non-null cell, in point then row order.
        Text columns (``occupancy_status``) are stored as numbers (a number as is, ``Occupied`` 1, anything else 0): the
        core's ``fdd.input_sample.value`` is numeric.
        """
        scales = _load("role_scales.json")["roles"]
        model_unit = {(p["equipment_id"], p["column"]): p.get("unit") for p in self.model["points"]}
        text_cols = {c["name"] for c in self.history_columns if c["type"] == "text"}

        def number(v: Any) -> float | None:
            if v is None:
                return None
            if isinstance(v, str):
                try:
                    return float(v)
                except ValueError:
                    return 1.0 if v.strip().lower() == "occupied" else 0.0
            return float(v)

        by_equip: dict[str, list[dict]] = {}
        for row in self.history:
            by_equip.setdefault(row["equipment_id"], []).append(row)
        points: list[dict] = []
        samples: list[tuple[str, str, int, float]] = []

        def add(point: dict, rows: list[dict], column: str) -> None:
            got = []
            for row in rows:
                v = number(row.get(column))
                if v is not None:
                    got.append((site_id, point["point_key"], row["ts"], v))
            if got:
                points.append(point)
                samples.extend(got)

        for eid in sorted(by_equip):
            for c in self.history_columns:
                col = c["name"]
                scale = scales.get(col)
                kind = "text" if col in text_cols else "bool" if scale == "boolean" else "numeric"
                add({"site_id": site_id, "point_key": f"{eid}/{col}", "equipment_id": eid, "role": col, "kind": kind,
                     "unit": model_unit.get((eid, col)), "si_unit": _unit_for(scale), "scale": scale}, by_equip[eid], col)
        for s in self.series:
            scale = scales.get(s["role"])
            add({"site_id": site_id, "point_key": s["series_id"], "equipment_id": s["equipment_id"], "role": s["role"],
                 "kind": "numeric", "unit": s["unit"], "si_unit": _unit_for(scale), "scale": scale, "series": True},
                by_equip.get(s["equipment_id"], []), s["role"])
        if samples:
            # Edge profile may repeat a stamp per point; SQL analytics joins on (point_key, t) once, as equip_frame ingest.
            by_key: dict[tuple[str, str, int], tuple[str, str, int, float]] = {}
            for row in samples:
                by_key[(row[0], row[1], row[2])] = row
            samples = sorted(by_key.values(), key=lambda r: (r[1], r[2]))
        return points, samples

    def to_engine_input(self) -> dict:
        """Every input relation of the SQL pack, keyed for a loader."""
        return {"historyColumns": self.history_columns, "history": self.history, "weather": self.weather,
                "authorizedSeries": self.authorized_series, "sensorHistory": self.sensor_history,
                "equipment": self.equipment, "utilityMonthly": self.utility_monthly,
                "utilityInterval": self.utility_interval, "inputPoint": self.input_point,
                **({"sweepSeries": self.sweep_series} if self.sweep_series else {})}

    def to_loader_json(self) -> dict:
        """Compact engine input: ``sensorHistory`` is replaced by ``series`` (the loader expands it from ``history``)."""
        d = self.to_engine_input()
        del d["sensorHistory"]
        d["sensorSeries"] = self.series
        return d

    # -- identity -----------------------------------------------------------------------------------------------------
    def canonical(self) -> dict:
        """What the content hash covers: everything except ``sensor_history`` (derived from history + series)."""
        out = {"generator": GENERATOR_VERSION, "seed": self.seed, "equips": self.equips, "days": self.days,
                "profile": self.profile, "step_seconds": self.step_seconds, "history_columns": self.history_columns,
                "history": self.history, "weather": self.weather, "authorized_series": self.authorized_series,
                "series": self.series, "equipment": self.equipment, "utility_monthly": self.utility_monthly,
                "utility_interval": self.utility_interval, "model": self.model, "role_map": self.role_map,
                "faults": self.faults, "meta": self.meta}
        if self.sweep_series:   # opt-in only: the published datasets hash exactly as before
            out["sweep_series"] = self.sweep_series
        return out

    def content_hash(self) -> str:
        """sha256 hex of the canonical serialization (sorted keys, compact, floats by repr, -0.0 as 0.0)."""
        blob = json.dumps(self.canonical(), sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                          default=_json_default, allow_nan=False)
        return hashlib.sha256(blob.encode("ascii")).hexdigest()

    def key(self) -> str:
        return f"{self.profile}/{self.seed}/{self.equips}/{self.days}"


def _json_default(o):  # pragma: no cover - only reached for unexpected types
    raise TypeError(f"not serializable: {type(o).__name__}")


def published_hashes() -> dict[str, str]:
    """The content hashes shipped with this package version, keyed ``profile/seed/equips/days``."""
    return dict(_load("parity_hashes.json")["hashes"])


def _unit_for(scale: str | None) -> str | None:
    return _SCALE_UNIT.get(scale or "")


def _build_model(equipment_ids, cols, rmap, timezone_name) -> dict:
    scales = _load("role_scales.json")["roles"]
    points = []
    for eid in equipment_ids:
        for c in cols:
            n = c["name"]
            points.append({"equipment_id": eid, "column": n, "role": rmap.get(n, n), "scale": scales.get(n),
                           "unit": _unit_for(scales.get(n))})
    return {"site": {"id": SITE_ID, "name": "Parity site", "timezone": timezone_name},
            "equipment": [{"id": eid, "site_id": SITE_ID, "kind": "ahu"} for eid in equipment_ids], "points": points}


def generate(seed: int = 0, equips: int = 2, days: int = 3, profile: str = "basic", *, step_seconds: int = STEP_SECONDS,
             gaps: bool = False, duplicate_role: bool = False, plant_sensors: bool = False,
             edge_features: Iterable[str] | None = None, declared_series: bool = False) -> Dataset:
    """Build a deterministic SI parity dataset.

    ``gaps`` / ``duplicate_role`` / ``plant_sensors`` are the options of the JS generator (``synthetic_dataset.js``);
    the defaults are what the parity and stress runs use. Equipment index 1 (and every odd one) is the "sick" unit
    with injected fault windows, index 0 is mostly healthy.

    ``edge_features`` (diagnostic, ``edge`` only): restrict the input-handling stress to a subset of ``EDGE_FEATURES``
    to bisect a divergence. The default (all features) is the published ``edge`` profile.

    ``declared_series`` (opt-in, default off so every published hash is unchanged): fill ``sweep_series`` with every bound
    series over its equipment's history window, as the NF hook declares the series it fetched (#1891). Two series differ:
    ``mixed_air_temperature`` of the last equipment was fetched but returned no sample (history column all NULL), and
    ``zone_air_temperature`` of the first equipment is requested from ``SWEEP_LEAD_S`` before to ``SWEEP_TAIL_S`` after its
    data, so both are assessed beyond the data they hold.
    """
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; expected one of {PROFILES}")
    if seed < 0 or equips < 1 or days < 1:
        raise ValueError("seed >= 0, equips >= 1 and days >= 1 are required")
    edge = profile == "edge"
    cols = history_columns()
    if profile == "inject":
        if equips < INJECT_EQUIPS or days < 2:
            raise ValueError(f"the inject profile needs equips >= {INJECT_EQUIPS} and days >= 2")
    rmap = role_map()
    sig = _Signals(seed)
    # basic starts Monday 2026-01-05 00:00 UTC; edge starts Friday 2026-03-06 so a 3+ day run crosses the US DST change
    t0 = _ms(2026, 3, 6) if edge else _ms(2026, 1, 5) + seed * 7 * 86400 * 1000  # edge stays put: the DST date is fixed
    steps = round((days * 86400) / step_seconds)

    def clock(i: int) -> tuple[int, float, bool]:
        ts = t0 + i * step_seconds * 1000
        if edge:  # local hour (America/Chicago): occupancy and the outdoor wave follow the wall clock, not UTC
            h = (((ts / 1000) / 3600) + chicago_offset_hours(ts)) % 24
        else:
            h = math.fmod((i * step_seconds) / 3600, 24)
        return ts, h, 6 <= h < 20

    ids = [f"AHU-{e + 1}" for e in range(equips)]
    per_equip: list[list[dict]] = []
    for e in range(equips):
        rows = []
        for i in range(steps):
            if gaps and e % 2 == 1 and 400 <= i < 440:
                continue
            ts, h, occ = clock(i)
            row: dict[str, Any] = {"equipment_id": ids[e], "ts": ts}
            for c in cols:
                n = c["name"]
                if c["type"] == "text":
                    row[n] = ("Occupied" if occ else "Unoccupied") if e == 0 else ("1.0" if occ else "0.0")
                else:
                    v = sig.signal(n, e, i, h, occ, step_seconds)
                    row[n] = None if v is None else _js_round(v * 1e6) / 1e6
            if e == 0 and i % 97 == 5:
                row["discharge_air_temperature"] = None
                row["mixed_air_temperature"] = None
            rows.append(row)
        per_equip.append(rows)

    faults: list[dict] = []
    meta: dict[str, Any] = {"t0_ms": t0, "steps": steps}
    if edge:
        feats = set(EDGE_FEATURES if edge_features is None else edge_features)
        if not feats <= set(EDGE_FEATURES):
            raise ValueError(f"unknown edge feature(s) {sorted(feats - set(EDGE_FEATURES))}")
        faults, edge_meta = _apply_edge(per_equip, ids, steps, step_seconds, seed, feats)
        meta.update(edge_meta)
        meta["dst"] = {"zone": "America/Chicago", "offset_before_h": -6, "offset_after_h": -5,
                       "transition_utc": "2026-03-08T08:00:00Z", "transition_ms": _ms(2026, 3, 8) + 8 * 3600 * 1000,
                       "in_range": t0 <= _ms(2026, 3, 8) + 8 * 3600 * 1000 < t0 + steps * step_seconds * 1000}
    if profile == "inject":
        meta.update(_apply_inject(per_equip, ids, steps, step_seconds))
    history = [row for rows in per_equip for row in rows]

    weather = []
    for i in range(0, steps, 4):  # every 20 min at 5 min history
        ts, h, _ = clock(i)
        oa = 8.888888888889 + 13.333333333333 * _wave(h, 24, -2.2)
        weather.append({"ts": ts, "outdoor_air_intake_temperature": oa, "weather_service_air_temperature": oa + 0.333333333333, "weather_service_air_dew_point_temperature": oa - 6.111111111111})

    sensor_units = list(_SENSOR_UNITS) + (list(_PLANT_SENSOR_UNITS) if plant_sensors else [])
    authorized, series, equipment = [], [], []
    for eid in ids:
        equipment.append({"building_id": SITE_ID, "equipment_id": eid})
        for role, unit in sensor_units:
            authorized.append({"site_id": SITE_ID, "equipment_id": eid, "role": role, "unit": unit})
        for role, unit in sensor_units:
            series.append({"equipment_id": eid, "series_id": f"series-{eid}-{role}", "role": role, "unit": unit})
        if duplicate_role:
            series.append({"equipment_id": eid, "series_id": f"series-{eid}-discharge_air_temperature-duplicate", "role": "discharge_air_temperature", "unit": "°C"})
    if duplicate_role:  # duplicate role: excluded by the rule
        authorized.append({"site_id": SITE_ID, "equipment_id": ids[0], "role": "discharge_air_temperature", "unit": "°C"})

    sweep_series: list[dict] = []
    if declared_series:
        sweep_series = _declared_sweep_series(history, series, ids)
        meta["declared_series"] = {"empty": [EMPTY_DECLARED, ids[-1]], "wide": [WIDE_DECLARED, ids[0]]}

    utility_monthly = [{"billing_period": "2026-01", "electric_energy": 5000.0}, {"billing_period": "2026-02", "electric_energy": 100.0}]
    utility_interval = []
    for i in range(0, steps, 3):
        utility_interval.append({"ts": t0 + i * step_seconds * 1000, "electric_energy": 3.3 + 1.2 * _wave(i, 288)})

    units = {a["role"]: a["unit"] for a in authorized}
    model = _build_model(ids, cols, rmap, "America/Chicago" if edge else "UTC")
    ds = Dataset(seed=seed, equips=equips, days=days, profile=profile, step_seconds=step_seconds,
                 history_columns=[{"name": c["name"], "type": "text" if c["type"] == "text" else "double"} for c in cols],
                 history=history, weather=weather, authorized_series=authorized, series=series, equipment=equipment,
                 utility_monthly=utility_monthly, utility_interval=utility_interval, model=model, role_map=rmap,
                 units=units, faults=faults, meta=meta, sweep_series=sweep_series)
    return _normalize(ds)


#: the declared-series stress (``generate(declared_series=True)``): the empty series' role, the wide-window role, and
#: how far the wide window reaches before and after the data (seconds)
EMPTY_DECLARED = "mixed_air_temperature"
WIDE_DECLARED = "zone_air_temperature"
SWEEP_LEAD_S = 2 * 3600
SWEEP_TAIL_S = 3 * 3600


def _declared_sweep_series(history: list[dict], series: list[dict], ids: list[str]) -> list[dict]:
    span: dict[str, list[int]] = {}
    for row in history:
        lo_hi = span.setdefault(row["equipment_id"], [row["ts"], row["ts"]])
        lo_hi[0], lo_hi[1] = min(lo_hi[0], row["ts"]), max(lo_hi[1], row["ts"])
    for row in history:   # fetched, but no sample came back: the whole column is NULL
        if row["equipment_id"] == ids[-1]:
            row[EMPTY_DECLARED] = None
    out = []
    for s in series:
        start, end = span[s["equipment_id"]]
        if s["equipment_id"] == ids[0] and s["role"] == WIDE_DECLARED:
            start, end = start - SWEEP_LEAD_S * 1000, end + SWEEP_TAIL_S * 1000
        out.append({"equipment_id": s["equipment_id"], "series_id": s["series_id"], "sensor_role": s["role"],
                    "unit": s["unit"], "window_start": start, "window_end": end})
    return out


def _normalize(ds: Dataset) -> Dataset:
    """Floats are floats and -0.0 is 0.0, so the content hash does not depend on how a value was computed."""
    def fix(v):
        if isinstance(v, bool) or v is None or isinstance(v, str):
            return v
        if isinstance(v, (int, float)):
            f = float(v)
            return 0.0 if f == 0.0 else f
        return v

    for row in ds.history:
        for k, v in row.items():
            if k not in ("equipment_id", "ts"):
                row[k] = fix(v)
    for r in ds.weather:
        for k in ("outdoor_air_intake_temperature", "weather_service_air_temperature", "weather_service_air_dew_point_temperature"):
            r[k] = fix(r[k])
    for r in ds.utility_interval:
        r["electric_energy"] = fix(r["electric_energy"])
    for r in ds.utility_monthly:
        r["electric_energy"] = fix(r["electric_energy"])
    return ds


# ---- the edge profile -----------------------------------------------------------------------------------------------

_NULL_COLS = ("mixed_air_temperature", "return_air_temperature", "zone_air_temperature", "outdoor_air_intake_relative_humidity", "discharge_air_static_pressure")


def _apply_edge(per_equip, ids, steps, step_seconds, seed, feats):
    """Mutate the per-equipment row lists in place (see the module docstring). Returns (faults, meta)."""
    rng = _Rng(seed, "edge")
    faults: list[dict] = []
    stats = {"null_cells": 0, "gap_rows_removed": 0, "gaps": [], "duplicates": 0, "swaps": 0, "jitter_s": 60}
    step_ms = step_seconds * 1000
    for e, rows in enumerate(per_equip):
        # 1. null runs (NULL cells, several samples long)
        for r in range(3 if "nulls" in feats else 0):
            col = _NULL_COLS[(e + r) % len(_NULL_COLS)]
            length = 6 + rng.below(15)
            start = rng.below(max(1, steps - length))
            for i in range(start, min(steps, start + length)):
                if rows[i][col] is not None:
                    rows[i][col] = None
                    stats["null_cells"] += 1
        # 2. planted faults with known windows (applied after the nulls, so they are intact)
        if steps >= 120 and "planted" in feats:
            start = int(steps * 0.15) + e % 3
            length = 48
            hold = next((rows[i]["discharge_air_temperature"] for i in range(start, start + length) if rows[i]["discharge_air_temperature"] is not None), None)
            if hold is not None:
                for i in range(start, start + length):
                    rows[i]["discharge_air_temperature"] = hold
                faults.append({"id": f"flatline-{ids[e]}", "equipment_id": ids[e], "column": "discharge_air_temperature", "kind": "flatline",
                               "value": hold, "start_ms": rows[start]["ts"], "end_ms": rows[start + length - 1]["ts"] + step_ms})
            start = int(steps * 0.65) + e % 3
            length = 24
            for i in range(start, start + length):
                rows[i]["zone_air_temperature"] = 80.0
            faults.append({"id": f"out-of-range-{ids[e]}", "equipment_id": ids[e], "column": "zone_air_temperature", "kind": "out_of_range",
                           "value": 80.0, "start_ms": rows[start]["ts"], "end_ms": rows[start + length - 1]["ts"] + step_ms})
        # 3. a 3 h hole (longer than 2 h) on every even unit
        if e % 2 == 0 and steps >= 288 and "gap" in feats:
            g0, glen = int(steps * 0.42), 36
            stats["gaps"].append({"equipment_id": ids[e], "start_ms": rows[g0]["ts"], "end_ms": rows[g0 + glen]["ts"]})
            stats["gap_rows_removed"] += glen
            del rows[g0:g0 + glen]
        # 4. timestamp jitter, +-60 s; less than half a step on short steps, so two samples never land on one instant
        jitter = min(60, (step_ms // 1000 - 1) // 2)
        for row in rows if "jitter" in feats else ():
            row["ts"] += (rng.below(2 * jitter + 1) - jitter) * 1000
        # 5. exact duplicate rows
        out = []
        for row in rows:
            out.append(row)
            if "duplicates" in feats and rng.below(150) == 0:
                out.append(dict(row))
                stats["duplicates"] += 1
        rows[:] = out
        # 6. out-of-order rows: swap a row with the one two places later
        k = 0
        while k < len(rows) - 2:
            if "out_of_order" in feats and rng.below(120) == 0:
                rows[k], rows[k + 2] = rows[k + 2], rows[k]
                stats["swaps"] += 1
                k += 3
            else:
                k += 1
    return faults, stats


# ---- the inject profile ---------------------------------------------------------------------------------------------
#
# ``basic`` never trips 34 rules with a pandas twin (see ``tests/parity/test_inject_profile.py``), so a match on ``basic`` alone
# proves nothing for them. ``inject`` is ``basic``
# plus one short window per silent rule: the window sets the inputs of that rule's SQL condition (fan on, run proof,
# the rule's own signals) for longer than its confirm time. Every value is unambiguous for both engines (a pump command
# of 1.0, not one between two engines' thresholds), so the profile measures agreement, not the open gaps. Windows sit on
# AHU-1 and AHU-3 and never overlap on one unit; AHU-2 (the sick unit) is left as basic, and AHU-4 (no run proof bound)
# carries the three whole-series signals (SCHED-247, FCU-SENSOR-NULL, XS-CLIP).

INJECT_EQUIPS = 4
#: the whole-series signals of AHU-4 (no window): SCHED-247 (fan never stops), FCU-SENSOR-NULL, XS-CLIP
_INJECT_SERIES_RULES = ("SCHED-247", "FCU-SENSOR-NULL", "XS-CLIP")

# the run proof of a window: fan (or pump) on, proven by status and by the resolved operating_status, loop enabled. It
# starts _INJECT_LEAD_STEPS samples before the signals do, so pandas' startup holdoff (SQL has none for some rules, #1646)
# has passed when the fault condition begins and both engines see the same first sample.
# coil temperatures that agree, so a fan-on window does not trip FC15 (a rise: out - in)
_COILS_QUIET = {"heating_coil_inlet_air_temperature": 12.777778, "heating_coil_outlet_air_temperature": 12.777778}
_FAN = {"supply_fan_command": 1, "supply_fan_operating_status": 1, "operating_status": 1, "operating_mode_status": 1,
        **_COILS_QUIET}
_PLANT = {"chilled_water_pump_command": 1.0, "pump_operating_status": 1, "operating_status": 1}
_PROOF_KEYS = frozenset(["supply_fan_command", "supply_fan_operating_status", "operating_status", "operating_mode_status",
                         "chilled_water_pump_command", "pump_operating_status"])
_INJECT_LEAD_STEPS = 3


def _alt(a, b):
    """A value that alternates ``a, b`` every sample of the window."""
    return lambda k: a if k % 2 == 0 else b


def _ramp(lo, hi, period):
    return lambda k: _js_round((lo + (hi - lo) * (0.5 - 0.5 * _wave(k, period, math.pi / 2))) * 1e6) / 1e6   # fdlibm sin: bit-stable


#: ``(rule, equipment index, start hour, hours, {column: value | f(k)})``; hours count from the series start (a Monday
#: 00:00 UTC), ``k`` is the sample index inside the window.
_INJECT_WINDOWS: list[tuple[str, int, float, float, dict]] = [
    # AHU-1, day 1
    ("AHU-DUCTHI", 0, 1.0, 2.0, {**_FAN, "discharge_air_static_pressure": 500.0}),
    ("FC13-SAT-HIGH", 0, 3.5, 2.0, {**_FAN, "cooling_valve_position_command": 100, "discharge_air_temperature": 18.0,
                                     "discharge_air_temperature_setpoint": 12.777778, "outdoor_air_intake_damper_position_command": 0}),
    ("TRIM-1", 0, 4.0, 2.0, {**_FAN, "discharge_air_static_pressure": 500.0, "discharge_air_static_pressure_setpoint": 373.26,
                              "discharge_air_static_pressure_reset_request_count": 0}),
    ("ECON-5", 0, 6.5, 2.0, {**_FAN, "heating_valve_position_command": 50, "outdoor_air_intake_temperature": 15.0,
                              "discharge_air_temperature_setpoint": 12.777778, "preheat_heating_coil_outlet_air_temperature": 20.0}),
    ("FCU-CLG-COIL", 0, 12.5, 2.0, {**_FAN, "cooling_valve_position_command": 100, "heating_valve_position_command": 0,
                                    "discharge_air_temperature": 24.0, "zone_air_temperature": 22.0}),
    ("FCU-DAMPER-POS", 0, 15.5, 2.0, {**_FAN, "damper_position_command": 80, "damper_position": 20}),
    ("AHU-OA-DMP-POS", 0, 16.0, 2.0, {**_FAN, "outdoor_air_intake_damper_position_command": 80,
                                       "outdoor_air_intake_damper_position": 20}),
    ("AHU-CLG-VLV-POS", 0, 16.5, 2.0, {**_FAN, "cooling_valve_position_command": 80, "cooling_valve_position": 20}),
    ("AHU-HTG-VLV-POS", 0, 17.0, 2.0, {**_FAN, "heating_valve_position_command": 80, "heating_valve_position": 20}),
    ("FCU-VALVE-PASS-HTG", 0, 18.5, 2.0, {**_FAN, "heating_valve_position_command": 0, "cooling_valve_position_command": 0,
                                          "discharge_air_temperature": 24.0, "zone_air_temperature": 20.0}),
    ("FC15", 0, 21.5, 2.0, {**_FAN, "heating_valve_position_command": 0, "cooling_valve_position_command": 0,
                            "outdoor_air_intake_damper_position_command": 50, "heating_coil_inlet_air_temperature": 10.0, "heating_coil_outlet_air_temperature": 25.0}),
    ("VAV-REHEAT-LEAK", 0, 9.5, 2.0, {**_FAN, "terminal_unit_heating_valve_position_command": 0, "terminal_unit_inlet_air_temperature": 13.0,
                                       "terminal_unit_discharge_air_temperature": 15.5}),
    # AHU-1, day 2
    ("VAV-3", 0, 24.5, 2.0, {**_FAN, "outdoor_air_intake_temperature": 30.0, "terminal_unit_heating_valve_position_command": 80,
                              "discharge_air_volume_flow_rate": 120.0}),
    # zone CO2 above the FCU-CO2-DAMPER level with the damper shut, in the evening (unoccupied, so ZONE-CO2-HI stays quiet); the
    # healthy zone CO2 (#1991) peaks under 1000 ppm, so this rule no longer fires on basic by accident
    ("FCU-CO2-DAMPER", 0, 44.0, 2.0, {**_FAN, "zone_air_co2": _ramp(1100.0, 1300.0, 24), "damper_position_command": 0}),
    ("VAV-4", 0, 27.5, 3.5, {**_FAN, "damper_position": 100, "discharge_air_volume_flow_rate": 120.0}),
    ("CHW-3", 0, 32.0, 2.0, {**_PLANT, "supply_chilled_water_temperature": 12.0, "supply_chilled_water_temperature_setpoint": 6.666667}),
    ("CHW-4", 0, 35.0, 2.0, {**_PLANT, "chilled_water_volume_flow_rate": 100.0}),
    ("CW-OPT-1", 0, 38.0, 2.0, {**_PLANT, "supply_condenser_water_temperature": 10.0, "weather_service_air_wet_bulb_temperature": 10.0}),
    ("FILTER-LOAD", 0, 41.0, 2.0, {**_FAN, "filter_air_pressure_delta": 400.0, "discharge_air_volume_flow_rate": 150.0}),
    # AHU-3, day 1
    ("FC4", 2, 1.0, 3.0, {**_FAN, "outdoor_air_intake_damper_position_command": 0, "cooling_valve_position_command": 0,
                          "heating_valve_position_command": _alt(0, 50)}),
    ("PID-HUNT-1", 2, 5.5, 2.0, {**_FAN, "outdoor_air_intake_damper_position_command": _alt(20, 80)}),
    ("SHORT-CYCLE", 2, 9.0, 2.0, {"boiler_operating_status": _alt(1, 0), "heating_coil_outlet_air_temperature": 12.777778}),
    ("XS-COPY", 2, 12.0, 4.0, {**_FAN, "return_air_temperature": _ramp(21.0, 23.0, 24)}),
    ("SV-SPIKE", 2, 17.0, 1.0, {**_FAN, "zone_air_temperature": _alt(22.0, 30.0)}),
    ("SV-STALE", 2, 19.5, 2.0, {**_FAN, "mixed_air_temperature": None}),
    ("WX-1", 2, 22.0, 1.0, {**_FAN, "outdoor_air_intake_temperature": _alt(10.0, 25.0)}),
    # AHU-3 has a web-weather column all day (AHU-1 has none): a few hours of it on AHU-1 would make pandas read that column
    # alone, while SQL falls back to the weather sidecar row by row (the OAT-METEO difference)
    ("ECON-6", 2, 28.5, 2.0, {**_FAN, "outdoor_air_intake_damper_position_command": 60, "weather_service_air_temperature": -10.0}),
    ("FCU-DEADBAND", 2, 23.5, 3.0, {"zone_cooling_air_temperature_setpoint": 21.0, "zone_heating_air_temperature_setpoint": 20.5}),
    # the zone comfort family (#1991), AHU-3 day 2, occupied hours. Every signal moves (a ramp), so the sensor sweeps stay quiet. The
    # temperature window lowers both setpoints and keeps the zone inside VAV-1's band (22.5 to 23.5 degC), so VAV-1 does not move.
    ("ZONE-CO2-HI", 2, 32.0, 2.0, {"zone_air_co2": _ramp(1300.0, 1500.0, 24)}),
    ("ZONE-RH", 2, 35.0, 2.0, {"zone_air_relative_humidity": _ramp(65.0, 75.0, 24)}),
    ("ZONE-TEMP-SP", 2, 38.0, 2.0, {"zone_cooling_air_temperature_setpoint": 18.0, "zone_heating_air_temperature_setpoint": 15.0,
                                     "zone_air_temperature": _ramp(22.5, 23.5, 24)}),
]


def inject_rules() -> tuple[str, ...]:
    """The rules the inject profile makes fire (sorted): the ones ``basic`` never trips."""
    return tuple(sorted({w[0] for w in _INJECT_WINDOWS} | set(_INJECT_SERIES_RULES)))


def _apply_inject(per_equip, ids, steps, step_seconds) -> dict:
    """Mutate the rows in place: the windows of ``_INJECT_WINDOWS`` and the whole-series signals of AHU-4. Returns the meta."""
    per_hour = 3600 // step_seconds
    windows = []
    for rule, e, start_h, hours, values in _INJECT_WINDOWS:
        i0, n = round(start_h * per_hour), round(hours * per_hour)
        if i0 + n > steps:
            raise ValueError(f"inject window {rule} ends after the series (needs {(i0 + n) / per_hour:.1f} h)")
        rows = per_equip[e]
        lead = {c: v for c, v in values.items() if c in _PROOF_KEYS}
        if "supply_fan_command" in lead:
            lead.update(_COILS_QUIET)
        for k in range(-_INJECT_LEAD_STEPS, 0):   # the proof alone, before the signals
            rows[i0 + k].update(lead)
        for k in range(n):
            row = rows[i0 + k]
            for col, v in values.items():
                row[col] = v(k) if callable(v) else v
        if rule == "XS-COPY":   # a copied signal that still moves: the discharge sensor repeats the return sensor to the digit
            for k in range(n):
                rows[i0 + k]["discharge_air_temperature"] = rows[i0 + k]["return_air_temperature"]
        windows.append({"rule": rule, "equipment_id": ids[e], "start_ms": rows[i0]["ts"], "end_ms": rows[i0 + n - 1]["ts"] + step_seconds * 1000})
    last = per_equip[3]   # AHU-4: no run proof bound
    for i, row in enumerate(last):
        row["supply_fan_operating_status"] = 1                       # SCHED-247: the fan never stops
        row["supply_fan_command"] = 1
        row["occupancy_status"] = "1.0"                              # 24/7 use is scheduled: SCHED-1 stays quiet (its NULL-zone handling differs)
        co2 = row["zone_air_co2"]
        row["zone_air_co2"] = None if co2 is None else min(co2 + 300.0, 1000.0)   # XS-CLIP: the CO2 sensor tops out at 1000 ppm
        if i >= len(last) // 20:
            row["zone_air_temperature"] = None                        # FCU-SENSOR-NULL: the zone sensor dies, 95 % of its readings are missing
    return {"inject": {"windows": windows}}
