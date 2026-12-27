"""Every measured temperature a rule reads is swept for sensor faults, or is left out for a stated reason."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

NOT_SWEPT = {
    "air_handling_unit_discharge_air_temperature": "the feeding air handler's sensor, swept there as discharge_air_temperature",
    "terminal_unit_inlet_air_temperature": "no limits agreed; never swept under another role",
    "cooling_coil_inlet_air_temperature": "no limits agreed; never swept under another role",
    "cooling_coil_outlet_air_temperature": "no limits agreed; never swept under another role",
    "heating_coil_inlet_air_temperature": "no limits agreed; never swept under another role",
    "heating_coil_outlet_air_temperature": "no limits agreed; never swept under another role",
    "preheat_heating_coil_outlet_air_temperature": "no limits agreed; never swept under another role",
}
#: Swept roles the rule does not list as an input, so a host that binds a rule's inputs never supplies them.
SWEPT_BUT_NOT_AN_INPUT = {
    "SV-RANGE": {"chilled_water_pressure_delta", "chilled_water_volume_flow_rate", "chiller_electric_power",
                 "return_condenser_water_temperature", "supply_condenser_water_temperature"},
    "SV-SPIKE": {"return_condenser_water_temperature", "supply_condenser_water_temperature"},
}


def _json(path: str):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_measured_temperatures_are_swept_or_excluded_with_a_reason():
    sweeps = _json("open_fdd/data/sensor_sweep_roles.json")
    swept = {role for roles in sweeps.values() for role in roles}
    measured = {
        r["role"] for r in _json("roles/openfdd-roles.json")["roles"]
        if r["rule_input"] and not r["derived"] and r["role"].endswith("_temperature")
        and (r.get("haystack") or {}).get("binding_scope") != "weather"
    }
    assert measured - swept == set(NOT_SWEPT)
    assert not set(NOT_SWEPT) & swept


def test_a_swept_role_is_an_input_of_the_rule_that_sweeps_it():
    catalog = _json("sql/fdd/generated/fdd-catalog.json")
    rules = {r["id"]: set(r["required_roles"]) | set(r["optional_roles"]) for r in catalog["rules"]}
    for rule_id, roles in catalog["sensor_sweep_roles"].items():
        assert set(roles) - rules[rule_id] == SWEPT_BUT_NOT_AN_INPUT.get(rule_id, set()), rule_id


def test_the_two_discharge_roles_share_sweeps_and_limits():
    sweeps = _json("open_fdd/data/sensor_sweep_roles.json")
    for rule_id, roles in sweeps.items():
        assert ("discharge_air_temperature" in roles) == ("terminal_unit_discharge_air_temperature" in roles), rule_id
    limits = {e["role"]: {k: v for k, v in e.items() if k not in ("role", "source")}
              for e in _json("open_fdd/data/sensor_sweep_limits.json")["roles"]}
    assert limits["terminal_unit_discharge_air_temperature"] == limits["discharge_air_temperature"]
