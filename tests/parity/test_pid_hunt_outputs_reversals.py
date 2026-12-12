"""#1954 / #1940: PID-HUNT-1 scores the same outputs and counts reversals the same way in SQL and pandas.

Outputs: the control outputs are the analog (PERCENT-scale) command roles of the roles contract, picked by role, never by column name.
A boolean start/stop command (supply fan, pump) cannot hunt; a raw column that only looks like an AO by its name is not a role.

Reversals: a reversal is a sign change between consecutive significant moves. Flat samples (inside the deadband, or no change) are
skipped, so up, flat, down is a reversal.
"""
from __future__ import annotations

import pandas as pd
import pytest

pytest.importorskip("duckdb")

from open_fdd.rules.pid_hunting import iter_control_output_series  # noqa: E402
from test_pid_hunt_or import _hours  # noqa: E402


def _hunt(k):
    return 20.0 if k % 2 == 0 else 80.0


def test_hunting_supply_fan_speed_alone_faults_in_both():
    sql, pandas = _hours(lambda k: {"supply_fan_speed_command": _hunt(k)})
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_hunting_terminal_unit_heating_valve_alone_faults_in_both():
    sql, pandas = _hours(lambda k: {"terminal_unit_heating_valve_position_command": _hunt(k)})
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_hunting_damper_position_command_alone_faults_in_both():
    sql, pandas = _hours(lambda k: {"damper_position_command": _hunt(k)})
    assert pandas > 0 and sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


@pytest.mark.parametrize("role", ["supply_fan_command", "return_fan_command", "chilled_water_pump_command", "condenser_water_pump_command"])
def test_boolean_command_is_not_a_hunting_output(role):
    """A start/stop command is not a modulating output, even if the values swing (a bad scale must not fault)."""
    sql, pandas = _hours(lambda k: {role: 100.0 if k % 2 == 0 else 0.0})
    assert sql == 0.0 and pandas == 0.0


def test_pandas_picks_outputs_by_role_not_by_column_name():
    idx = pd.date_range("2026-01-01", periods=5, freq="5min")
    df = pd.DataFrame({"supply_fan_speed_command": 50.0, "supply_fan_command": 50.0, "pump-cmd": 50.0, "hw-pump-cmd": 50.0,
                       "control-output-pct": 50.0, "ahu1_chw_valve_pct": 50.0, "reheat_valve_cmd": 50.0}, index=idx)
    assert [label for label, _ in iter_control_output_series(df)] == ["supply_fan_speed_command"]


# 0, 100, 100 repeating: up, flat, down, up, flat, down ... the reversal is across the flat sample; 0..100 passes span and variation
def _plateau(k):
    return (0.0, 100.0, 100.0)[k % 3]


def test_reversals_across_flat_plateaus_count_in_both():
    sql, pandas = _hours(lambda k: {"cooling_valve_position_command": _plateau(k)})
    assert pandas > 0, "pandas ignores flat samples between moves, so this hunts"
    assert sql > 0
    assert sql == pytest.approx(pandas, abs=0.02)


def test_sub_deadband_wiggle_between_moves_is_flat():
    # 0, 100, 100.4, 100, 0, 0.4, 0, 100 ...: the 0.4 steps are inside the 1 percent deadband, so the moves still alternate
    pattern = (0.0, 100.0, 100.4, 100.0, 0.0, 0.4)
    sql, pandas = _hours(lambda k: {"cooling_valve_position_command": pattern[k % 6]})
    assert sql == pytest.approx(pandas, abs=0.02)


def test_pandas_outputs_are_the_registry_roles():
    """The pandas list and the SQL binding come from one set: the registry's PID-HUNT-1 roles less the gate roles."""
    import yaml
    from pathlib import Path
    from open_fdd.rules.cookbook_catalog import CONTROL_OUTPUT_ROLES

    reg = yaml.safe_load((Path(__file__).resolve().parents[2] / "sql" / "fdd" / "registry.yaml").read_text(encoding="utf-8"))
    rule = next(r for r in reg["rules"] if r["rule_id"] == "PID-HUNT-1") if isinstance(reg, dict) and "rules" in reg else \
        next(r for r in reg if r["rule_id"] == "PID-HUNT-1")
    gates = {"operating_mode_status", "supply_fan_operating_status", "supply_fan_command", "operating_status"}
    assert set(CONTROL_OUTPUT_ROLES) == set(rule["optional_roles"]) - gates
