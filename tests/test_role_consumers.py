"""Every role the analytics and hooks consume is a contract role (roles/openfdd-roles.json), with consistent units.

The FDD rules are covered by tests/test_roles_contract.py and tests/test_catalog_bindings.py. This file covers the
other consumers: sql/analytics/*.json, sql/fdd/run_proof.json, the role constants of open_fdd/analytics/*.py and the
role literals of the NF hooks. A name that is not a contract role must sit in EXEMPTIONS with a reason; an exemption
that nothing uses any more fails the test, so the list cannot go stale.
"""
from __future__ import annotations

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
    return out


def _consumers() -> dict[str, set[str]]:
    merged = {**_python_roles(), **_json_roles(), **_js_roles()}
    return {src: names for src, names in merged.items() if names}


def _used_names() -> set[str]:
    return set().union(*_consumers().values())


def _is_contract_role(name: str) -> bool:
    return resolve_role(name) in roles_by_name()


def test_collection_is_not_vacuous():
    sources = _consumers()
    assert len(sources) >= 15, sorted(sources)
    for must in ("sql/analytics/motor_roles.json", "sql/fdd/run_proof.json", "nf-app/hooks/fdd.js",
                 "nf-app/hooks/analytics.js", "open_fdd.analytics.point_stats.METER_ROLES",
                 "open_fdd.analytics.box_plot.BOX_ROLES", "sql_mech_cooling._ladder(CHW_PLANT)"):
        assert must in sources, must
    used = _used_names()
    assert {"zone_air_temperature", "supply_fan_command", "chiller_command", "operating_status"} <= used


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
    assert len(rules) == 85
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
