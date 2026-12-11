"""#1992: VAV-REHEAT-LEAK, a leaking terminal-unit heating valve, in SQL and pandas.

The valve command is at or below ``htg_inactive_max`` (5 %), the box has airflow above the floor, and the discharge air is
warmer than the inlet air by more than ``eps_rise`` (1.67 K), for the confirm time (15 min). An unknown valve, inlet
temperature or airflow is not assessed. SQL and pandas agree to the sample, with no startup holdoff in either.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

RULE = "VAV-REHEAT-LEAK"
HOURS = 4          # well past the 15 min confirm time
T_IN = 13.0        # degC
FLOW = 120.0       # L/s, above the 11.8 L/s floor
FAN = {"supply_fan_command": 1, "supply_fan_operating_status": 1, "operating_status": 1, "operating_mode_status": 1}
BASE = {"terminal_unit_heating_valve_position_command": 0, "terminal_unit_inlet_air_temperature": T_IN,
        "terminal_unit_discharge_air_temperature": T_IN + 4.0, "discharge_air_volume_flow_rate": FLOW}


def _hours(**over):
    ds = generate(0, 1, 1, "basic")
    eq = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == eq][: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(FAN, **{**BASE, **over})
    ds = dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        out = ad.run([RULE])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(out[RULE][0]["fault_hours"] or 0.0)
    pandas = reference(ds, [RULE])[RULE][eq]["pandas"]
    return sql, float(pandas or 0.0)


# (case, overrides, faults?)
CASES = [
    ("valve shut with a rise", {}, True),
    ("valve at the inactive ceiling", {"terminal_unit_heating_valve_position_command": 5}, True),
    ("valve shut with no rise", {"terminal_unit_discharge_air_temperature": T_IN + 0.5}, False),
    ("valve shut, rise just under eps_rise", {"terminal_unit_discharge_air_temperature": T_IN + 1.5}, False),
    ("valve open with a rise is an active coil", {"terminal_unit_heating_valve_position_command": 50}, False),
    ("valve just above the ceiling", {"terminal_unit_heating_valve_position_command": 6}, False),
    ("no airflow is not assessed", {"discharge_air_volume_flow_rate": 0.0}, False),
    ("airflow under the floor is not assessed", {"discharge_air_volume_flow_rate": 5.0}, False),
    ("missing airflow is not assessed", {"discharge_air_volume_flow_rate": None}, False),
    ("missing inlet temperature is not assessed", {"terminal_unit_inlet_air_temperature": None}, False),
    ("missing discharge temperature is not assessed", {"terminal_unit_discharge_air_temperature": None}, False),
    ("missing valve command is unknown, not shut", {"terminal_unit_heating_valve_position_command": None}, False),
    ("a cooler discharge is not a leak", {"terminal_unit_discharge_air_temperature": T_IN - 4.0}, False),
    # Review 10: the fan gate is 0.05 on the command (no status), as pandas, not 0.5
    ("fan command 0.3 with no status is on", {"supply_fan_operating_status": None, "supply_fan_command": 0.3}, True),
    ("fan command 0.03 with no status is off", {"supply_fan_operating_status": None, "supply_fan_command": 0.03}, False),
]


@pytest.mark.parametrize("case,over,faults", CASES, ids=[c[0] for c in CASES])
def test_sql_and_pandas_agree(case, over, faults):
    sql, pandas = _hours(**over)
    assert (sql > 0) == faults, f"SQL {sql} h"
    assert (pandas > 0) == faults, f"pandas {pandas} h"
    assert sql == pytest.approx(pandas, abs=1e-6)
    if faults:
        assert sql == pytest.approx(HOURS - 0.25 - 1 / 12, abs=0.1)   # confirm time (15 min) leaves the rest of the window


def test_unit_ventilators_bind_to_the_fan_coil_leak_rules_by_kind():
    """#1992: a Haystack ``unitVent`` equip has the kind ``zone_other``, which both fan-coil valve-pass rules list."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    kinds = json.loads((root / "sql/fdd/equipment_kinds.json").read_text(encoding="utf-8"))
    assert "unitVent" in kinds["zone_other"]
    tuning = {r["rule_id"]: r for r in json.loads((root / "sql/fdd/tuning_catalog.json").read_text(encoding="utf-8"))["rules"]}
    for rid in ("FCU-VALVE-PASS-HTG", "FCU-VALVE-PASS-CLG"):
        assert "zone_other" in tuning[rid]["equipment_kinds"], rid


def test_flow_on_min_default_is_one_number_in_registry_and_pandas():
    """Every rule's flow_on_min default in registry.yaml equals ``FLOW_ON_MIN_DEFAULT`` (the 11.798689 drift, #1992)."""
    from pathlib import Path

    import yaml

    from open_fdd.rules.cookbook_catalog import FLOW_ON_MIN_DEFAULT

    registry = yaml.safe_load((Path(__file__).resolve().parents[2] / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))
    rules = registry["rules"] if isinstance(registry, dict) else registry
    found = {r["rule_id"]: r["parameters"]["flow_on_min"]["default"] for r in rules if "flow_on_min" in (r.get("parameters") or {})}
    assert RULE in found
    assert {rid: d for rid, d in found.items() if d != FLOW_ON_MIN_DEFAULT} == {}
