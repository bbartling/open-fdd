"""Every role the analytics and hooks consume is a contract role (roles/openfdd-roles.json), with consistent units.

The FDD rules are covered by tests/test_roles_contract.py and tests/test_catalog_bindings.py. This file covers the
other consumers: sql/analytics/*.json, sql/fdd/run_proof.json, the role constants of open_fdd/analytics/*.py and the
role literals of the NF hooks. A name that is not a contract role must sit in EXEMPTIONS with a reason; an exemption
that nothing uses any more fails the test, so the list cannot go stale.
"""
from __future__ import annotations

import ast
import importlib
import json
import math
import re
from pathlib import Path

import pytest

from open_fdd.role_vocab import resolve_role, roles_by_name, wire_unit

ROOT = Path(__file__).resolve().parents[1]
_5_1 = "contract role in 5.1.0 (#1833)"

# Names that are consumed but are not contract roles. Each is a known gap, not an endorsement.
EXEMPTIONS: dict[str, str] = {
    "power_kw": f"meter/fuel kind label in point_stats METER/FUEL/MV_ROLES; {_5_1}",
    "gas_therm": f"fuel meter kind label in point_stats; {_5_1}",
    "gas_ccf": f"fuel meter kind label in point_stats; {_5_1}",
    "fuel_gal": f"fuel meter kind label in point_stats; {_5_1}",
    "steam_mlb": f"steam meter kind label in point_stats; {_5_1}",
    "water_gal": f"water meter kind label in point_stats; {_5_1}",
    "compressor-cmd": f"pandas/Haystack-style key in the mech-cooling ladder and core.py; {_5_1}",
    "dx-cool-cmd": f"pandas/Haystack-style key in the mech-cooling ladder; {_5_1}",
    "compressor-stage-1": f"pandas/Haystack-style key (COMPRESSOR_STAGES); {_5_1}",
    "compressor-stage-2": f"pandas/Haystack-style key (COMPRESSOR_STAGES); {_5_1}",
    "cool-stage": f"pandas/Haystack-style key (COMPRESSOR_STAGES); {_5_1}",
    "dx-stage": f"pandas/Haystack-style key (COMPRESSOR_STAGES); {_5_1}",
    "dx-cooling": f"pandas/Haystack-style key in the DX ladder; {_5_1}",
    "unit-cooling-status": f"pandas/Haystack-style key (heat pump cooling mode); {_5_1}",
    "heat-pump-cooling-status": f"pandas/Haystack-style key (heat pump cooling mode); {_5_1}",
    "compressor-power": f"pandas/Haystack-style key in the mech-cooling ladder; {_5_1}",
    "compressor-current": f"pandas/Haystack-style key in the mech-cooling ladder; {_5_1}",
    "vrf-outdoor-compressor-status": f"pandas/Haystack-style key (VRF run proof); {_5_1}",
    "hw-pump-cmd": f"pandas/Haystack-style pump command key in core.py; {_5_1}",
    "pump-cmd": f"pandas/Haystack-style pump command key in core.py; {_5_1}",
    "elec-power": f"pandas-only electric meter key in metering.py; {_5_1}",
    "building-power": f"pandas-only electric meter key in metering.py; {_5_1}",
    "meter-power": f"pandas-only electric meter key in metering.py; {_5_1}",
    "gas-flow": f"pandas-only gas meter key in metering.py; {_5_1}",
    "gas-rate": f"pandas-only gas meter key in metering.py; {_5_1}",
    "nat-gas-flow": f"pandas-only gas meter key in metering.py; {_5_1}",
    "gas-therm-rate": f"pandas-only gas meter key in metering.py; {_5_1}",
    "bas-outside-air-temp": f"pandas-style BAS outside-air key in sql_runtime OAT_ROLES; {_5_1}",
    "equipment-enable": f"pandas/Haystack-style run-proof key in core.py; {_5_1}",
    "motor-on": f"pandas/Haystack-style motor run key in charts.py and units.py; {_5_1}",
    "zone-damper": f"pandas/Haystack-style damper fallback column in vav_health.py; {_5_1}",
    "zone-humidity": f"pandas/Haystack-style zone humidity key in the display-unit map of units.py; {_5_1}",
    "hw-pump-status": f"pandas/Haystack-style pump status key in the display-unit map of units.py; {_5_1}",
    "control-output-pct": f"pandas-only control-output sweep key in the display-unit map of units.py; {_5_1}",
    "compressor-stage": "run-proof label for the OR of the compressor-stage-N columns (core.py, sql_mech_cooling), not a point role",
    "tower_status": "internal signal label for cooling-tower run state in core.py pump/tower discovery; stays a tag",
    "outside-air-enthalpy": f"pandas/Haystack-style weather key in the SITE_ROLES of anomaly/activity.py; {_5_1}",
    "outside-air-dewpoint-temp": f"pandas/Haystack-style weather key in the SITE_ROLES of anomaly/activity.py; {_5_1}",
    "outside-air-wetbulb-temp": f"pandas/Haystack-style weather key in the SITE_ROLES of anomaly/activity.py; {_5_1}",
    "fan": "internal economizer SQL tag (ROLES in sql_economizer.py), not a point role; stays a tag",
    "oat": "internal economizer SQL tag (ROLES in sql_economizer.py), not a point role; stays a tag",
}

# Contract units with no quantity in open_fdd/data/units.json (the audit's known gaps).
UNIT_QUANTITY_GAPS = {"A": "no electric-current quantity", "NUM": "no count quantity"}
UNIT_TO_QUANTITIES = {
    "DEG_C": ("temperature",),
    "PA": ("pressure_air", "pressure_water"),
    "L-PER-SEC": ("flow_air", "flow_water"),
    "PERCENT": ("percent",),
    "PERCENT_RH": ("humidity",),
    "PPM": ("concentration",),
    "KiloW": ("power",),
    "KiloW-HR": ("energy",),
}
UNIT_SI = {"DEG_C": "°C", "PA": "Pa", "L-PER-SEC": "L/s", "PERCENT": "%", "PERCENT_RH": "%", "PPM": "ppm",
           "KiloW": "kW", "KiloW-HR": "kWh"}

ANALYTICS_MODULES = ("core", "metering", "point_stats", "box_plot", "sql_runtime", "sql_economizer", "sql_mech_cooling")
CONST_NAME = re.compile(r"(ROLES|ROLE_ORDER|_STAGES|_MODE)$")
# Role literals of modules that hold no role constant: every string that looks like a role, found with ast.
LITERAL_MODULES = ("core", "charts", "units", "vav_health", "sql_mech_cooling", "topology_enrich", "load_satisfaction",
                   "anomaly/activity", "box_plot")
_ROLE_WORD = r"(?:temperature|status|command|position|setpoint|pressure|power|energy|fraction|current|humidity|rate)"
PY_SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*_" + _ROLE_WORD + "$")
PY_HYPHEN = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")
# Strings that match the shape above but are not point roles.
NOT_ROLES: dict[str, str] = {
    "enable_setpoint": "substring of a name filter in core.py",
    "maximum_rate": "event field name in core.py",
    "assessed_fraction": "output field name in anomaly/activity.py",
    "filter_status": "output column name in box_plot.py",
    "utf-8": "file encoding",
    "web-oa": "name prefix test in anomaly/activity.py",
}
JS_QUANTITY_FILE = "nf-app/hooks/lib/engines.js"
JS_FILES = ("nf-app/hooks/fdd.js", "nf-app/hooks/analytics.js", "nf-app/hooks/lib/sql-analytics.js")
# A quoted snake_case token ending in a role-like word, or a JS constant whose name says ROLE.
JS_LITERAL = re.compile(
    r"'([a-z][a-z0-9]*(?:_[a-z0-9]+)*_(?:temperature|status|command|position|setpoint|pressure|power|energy|fraction|current|humidity))'")
JS_ROLE_CONST = re.compile(r"\bconst\s+\w*ROLE\w*\s*=\s*([^;]+);")
JS_QUOTED = re.compile(r"'([a-z][a-z0-9_-]*)'")


def _json(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _flat(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (tuple, list, set, frozenset)):
        for item in value:
            yield from _flat(item)


def _python_roles() -> dict[str, set[str]]:
    """Role names per source, from module-level role constants and the mech-cooling ladder."""
    out: dict[str, set[str]] = {}
    for mod_name in ANALYTICS_MODULES:
        mod = importlib.import_module(f"open_fdd.analytics.{mod_name}")
        for attr, value in vars(mod).items():
            if attr.isupper() and CONST_NAME.search(attr) and isinstance(value, (tuple, list, frozenset, set)):
                names = set(_flat(value))
                if names:
                    out.setdefault(f"open_fdd.analytics.{mod_name}.{attr}", set()).update(names)
    ladder = importlib.import_module("open_fdd.analytics.sql_mech_cooling")._ladder
    for et in ("CHW_PLANT", "AHU", "RTU", "HP", "VRF"):
        tiers, gate = ladder(et)
        names = set(gate)
        for tier in tiers:
            names.update(_flat(tier.alts))
        out[f"sql_mech_cooling._ladder({et})"] = names
    return out


def _literal_roles() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for mod in LITERAL_MODULES:
        rel = f"open_fdd/analytics/{mod}.py"
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        names = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                 and (PY_SNAKE.match(n.value) or PY_HYPHEN.match(n.value)) and n.value not in NOT_ROLES}
        out[rel] = names
    return out


def _json_roles() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    motor = _json("sql/analytics/motor_roles.json")
    names: set[str] = set()
    for fam in motor["families"]:
        names.update(fam["status"])
        names.update(fam["command"])
    out["sql/analytics/motor_roles.json"] = names
    proof = _json("sql/fdd/run_proof.json")
    out["sql/fdd/run_proof.json"] = {proof["role"], *proof["own"]["status"], *proof["own"]["command"]}
    return out


def _js_roles() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for rel in JS_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        names = set(JS_LITERAL.findall(text))
        for init in JS_ROLE_CONST.findall(text):
            names.update(JS_QUOTED.findall(init))
        out[rel] = names
    text = (ROOT / JS_QUANTITY_FILE).read_text(encoding="utf-8")
    block = re.search(r"const QUANTITY = \{(.*?)^\};", text, re.S | re.M)
    assert block, "QUANTITY map not found in engines.js"
    out[f"{JS_QUANTITY_FILE} QUANTITY"] = set(re.findall(r"([a-z][a-z0-9_]*):", block.group(1)))
    return out


def _consumers() -> dict[str, set[str]]:
    merged = {**_python_roles(), **_literal_roles(), **_json_roles(), **_js_roles()}
    return {src: names for src, names in merged.items() if names}


def _used_names() -> set[str]:
    return set().union(*_consumers().values())


def _is_contract_role(name: str) -> bool:
    return resolve_role(name) in roles_by_name()


def test_collection_is_not_vacuous():
    sources = _consumers()
    assert len(sources) >= 25, sorted(sources)
    for must in ("sql/analytics/motor_roles.json", "sql/fdd/run_proof.json", "nf-app/hooks/fdd.js",
                 "nf-app/hooks/analytics.js", "open_fdd.analytics.point_stats.METER_ROLES",
                 "open_fdd.analytics.box_plot.BOX_ROLES", "sql_mech_cooling._ladder(CHW_PLANT)",
                 "open_fdd/analytics/core.py", "open_fdd/analytics/charts.py", "open_fdd/analytics/units.py",
                 "open_fdd/analytics/vav_health.py", "open_fdd/analytics/sql_mech_cooling.py",
                 "open_fdd/analytics/anomaly/activity.py", "nf-app/hooks/lib/engines.js QUANTITY"):
        assert must in sources, must
    used = _used_names()
    assert {"equipment-enable", "motor-on", "zone-damper", "zone_air_temperature", "supply_fan_command", "chiller_command", "operating_status"} <= used


def test_every_consumed_role_is_a_contract_role_or_an_exemption():
    bad: dict[str, list[str]] = {}
    for src, names in _consumers().items():
        for name in sorted(names):
            if not _is_contract_role(name) and name not in EXEMPTIONS:
                bad.setdefault(name, []).append(src)
    assert not bad, f"consumed but neither a contract role nor in EXEMPTIONS: {bad}"


def test_exemptions_are_used_and_not_contract_roles():
    used = _used_names()
    stale = sorted(set(EXEMPTIONS) - used)
    assert not stale, f"EXEMPTIONS no longer consumed anywhere, delete them: {stale}"
    now_roles = sorted(n for n in EXEMPTIONS if _is_contract_role(n))
    assert not now_roles, f"EXEMPTIONS that are contract roles now, delete them: {now_roles}"
    for name, reason in EXEMPTIONS.items():
        assert reason.strip(), name


def _resolved_consumed_roles() -> set[str]:
    return {resolve_role(n) for n in _used_names() if _is_contract_role(n)}


def test_units_match_the_input_contract_and_units_json():
    contract = _json("sql/fdd/input_contract.json")["roles"]
    quantities = _json("open_fdd/data/units.json")["quantities"]
    by_name = roles_by_name()
    resolved = _resolved_consumed_roles()
    assert len(resolved) >= 30
    for role in sorted(resolved):
        unit = wire_unit(by_name[role])
        if role in contract:  # contract-only feedback roles (e.g. heating_valve_position) are not history columns
            expected = unit or ("enumeration" if by_name[role].get("value_type") == "enumeration" else "boolean")
            assert contract[role]["scale"] == expected, role
        if unit is None:
            assert "boolean" in quantities, role
        elif unit in UNIT_QUANTITY_GAPS:
            continue
        else:
            assert unit in UNIT_TO_QUANTITIES, f"{role}: unit {unit} has no quantity mapping in this test"
            hits = [q for q in UNIT_TO_QUANTITIES[unit] if q in quantities and quantities[q]["si"] == UNIT_SI[unit]]
            assert hits, f"{role}: unit {unit} has no matching SI quantity in open_fdd/data/units.json"


def test_unit_quantity_gaps_are_still_roles_file_units():
    roles_units = {wire_unit(r) for r in roles_by_name().values()}
    for unit in UNIT_QUANTITY_GAPS:
        assert unit in roles_units, f"{unit} is no longer a roles-file unit"
    quantities = _json("open_fdd/data/units.json")["quantities"]
    assert not any(q["si"] in ("A", "") and k not in ("fraction", "boolean") for k, q in quantities.items())


def test_every_rule_input_in_the_shipped_catalog_resolves():
    catalog = _json("nf-app/static/fdd-catalog.json")
    contract = _json("sql/fdd/input_contract.json")["roles"]
    rules = catalog["rules"]
    assert len(rules) == 92
    assert [r["id"] for r in rules] == [r["id"] for r in _json("sql/fdd/generated/fdd-catalog.json")["rules"]]
    names: set[str] = set()
    for rule in rules:
        assert not rule.get("unmapped_roles"), rule["id"]
        names.update(rule["required_roles"])
        names.update(rule["optional_roles"])
    sweep = catalog["sensor_sweep_roles"]
    for roles in sweep.values():
        names.update(roles)
    assert len(names) >= 74
    by_name = roles_by_name()
    for name in sorted(names):
        assert name in by_name, f"rule input {name!r} is not a canonical role"
        assert name in contract, f"rule input {name!r} is not in input_contract.json"


@pytest.mark.xfail(strict=True, reason="5.1.0 (#1832): limits are 0-1 on PERCENT roles")
def test_pid_hunting_limits_are_in_the_percent_unit_of_the_command_roles():
    from open_fdd.analytics import point_stats

    by_name = roles_by_name()
    assert all(wire_unit(by_name[r]) == "PERCENT" for r in ("cooling_valve_position_command",
               "heating_valve_position_command", "outdoor_air_intake_damper_position_command"))
    # An 8 % standard deviation is 8 percentage points on a 0-100 role, so the variance limit is 64.
    assert math.isclose(point_stats.PID_VAR_LIMIT_COMMAND, 64.0)


# units.py names a display unit per role; it must agree with the contract scale (the roles file), family by family.
DISPLAY_UNIT_SCALES = {"°F": {"DEG_C"}, "%": {"PERCENT", "PERCENT_RH"}, "bool": {"boolean"}, "in. w.c.": {"PA"},
                       "cfm": {"L-PER-SEC"}}
# Known disagreements, each with a strict xfail below.
UNITS_DISAGREEMENTS = {"supply_fan_command"}


def _units_disagreements() -> set[str]:
    from open_fdd.analytics.units import DEFAULT_ROLE_UNITS

    contract = _json("sql/fdd/input_contract.json")["roles"]
    out = set()
    for role, unit in DEFAULT_ROLE_UNITS.items():
        if role in contract and unit in DISPLAY_UNIT_SCALES and contract[role]["scale"] not in DISPLAY_UNIT_SCALES[unit]:
            out.add(role)
    return out


def test_units_py_agrees_with_the_contract_scale_except_known_gaps():
    assert _units_disagreements() == UNITS_DISAGREEMENTS


@pytest.mark.xfail(strict=True, reason="5.1.0 (#1832): units.py labels supply_fan_command '%'; the contract says boolean. "
                   "Changing it moves the fan out of the pct lane and out of the FC1 fan-percent plot, so it is not a label-only fix")
def test_units_py_supply_fan_command_is_boolean():
    from open_fdd.analytics.units import DEFAULT_ROLE_UNITS

    assert DEFAULT_ROLE_UNITS["supply_fan_command"] == "bool"


def test_ahu_actuator_feedback_roles_are_rule_inputs():
    """#2002: OA damper, cooling and heating valve position feedback roles drive AHU cmd/fb rules."""
    contract = _json("sql/fdd/input_contract.json")["roles"]
    for role in (
        "outdoor_air_intake_damper_position",
        "cooling_valve_position",
        "heating_valve_position",
    ):
        assert role in roles_by_name()
        assert role in contract
