"""#1916: one fan-on test in SQL and pandas, checked with a fractional fan status and a fractional fan command.

The shared definition (``FAN_ON_MIN`` = 0.05, a fraction): the supply fan is on when its status is above it, else when its
command is above it, else (neither bound) on. SQL took the status above 0.05 and the command above 0.5; pandas the status
above 0.5 and the command above 0.01 (GL36 ``_fan``), 0.10 (FCU) or 0.05 (others). A 0/1 status hid that, because the
parity dataset never holds a fan at a fraction. A hand-built series holds each rule's fault condition for hours with the
fan at a fraction: SQL == pandas, and the fault shows only when the fan is on.

ECON-2 and TRIM-1 have no fan test of their own in SQL or pandas: pandas gates them on the fan (operational gate) and SQL on
the resolved run proof (``operating_status``), which the binding layer takes from the same status, else command. The
test resolves ``operating_status`` that way, as the dataset does.
"""
from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402
from open_fdd.rules.cookbook_catalog import FAN_ON_MIN  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HOURS = 4
QUIET_ROWS = 12          # one hour at the 5 min step in which the fault condition is absent (no startup-holdoff edge)

#: the fault condition of each rule (SI; valve and damper commands in percent, as the parity dataset), held for the series
FAULT = {
    "FC7": dict(discharge_air_temperature=10.0, discharge_air_temperature_setpoint=15.0, heating_valve_position_command=100),
    "ECON-1": dict(outdoor_air_intake_damper_position_command=0.0, outdoor_air_intake_temperature=20.0),
    "ECON-5": dict(preheat_heating_coil_outlet_air_temperature=30.0, discharge_air_temperature_setpoint=15.0,
                   outdoor_air_intake_temperature=5.0, heating_valve_position_command=100),
    "ECON-6": dict(outdoor_air_intake_damper_position_command=100, weather_service_air_temperature=-10.0),
    "ECON-2": dict(outdoor_air_intake_temperature=25.0, outdoor_air_intake_damper_position_command=100),
    "TRIM-1": dict(discharge_air_static_pressure=600.0, discharge_air_static_pressure_reset_request_count=0),
}
#: ECON-2 and TRIM-1 are gated, not fan-tested: the quiet hour keeps the pandas 300 s gate startup off the fault edge
QUIET = {
    "ECON-2": dict(outdoor_air_intake_temperature=5.0),
    "TRIM-1": dict(discharge_air_static_pressure=100.0),
}

#: (status, command, fan on): a fraction on each side, status first, below the threshold, and a status that overrules a command
CASES = {
    "status_fraction": (0.3, 0.0, True),
    "command_fraction": (None, 0.3, True),
    "status_below_min": (0.02, 1.0, False),
    "command_below_min": (None, 0.02, False),
    "status_off_command_on": (0.0, 1.0, False),
}


def _dataset(rule, status, command):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]]
    rows = rows[: HOURS * 3600 // ds.step_seconds]
    for i, r in enumerate(rows):
        r.update(FAULT[rule])
        if i < QUIET_ROWS:
            r.update(QUIET.get(rule, {}))
        r.update(supply_fan_operating_status=status, supply_fan_command=command)
        # the resolved run proof: the status, else the command, on its own scale (run_proof.json: own status, then command)
        r.update(operating_status=status if status is not None else command)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


def _hours(rule, ds):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        rows = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    sql = float(rows[rule][0]["fault_hours"] or 0.0)
    pandas = reference(ds, [rule])[rule][ds.equipment[0]["equipment_id"]]["pandas"]
    return sql, float(pandas or 0.0)


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("rule", sorted(FAULT))
def test_sql_and_pandas_share_the_fan_on_test(rule, case):
    status, command, on = CASES[case]
    sql, pandas = _hours(rule, _dataset(rule, status, command))
    assert sql == pytest.approx(pandas, abs=0.02), f"{rule} {case}: SQL {sql} h vs pandas {pandas} h"
    assert (pandas > 0) == on, f"{rule} {case}: fan {'on' if on else 'off'} but pandas {pandas} h"


def _cmd1(status, command):
    ds = generate(0, 1, 1, "basic")
    rows = [dict(r) for r in ds.history if r["equipment_id"] == ds.equipment[0]["equipment_id"]][: HOURS * 3600 // ds.step_seconds]
    for r in rows:
        r.update(supply_fan_operating_status=status, supply_fan_command=command, operating_status=1.0)
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1])


@pytest.mark.parametrize("status,command,mismatch", [(0.3, 0.3, False), (0.0, 0.3, True), (0.3, 0.0, True), (0.02, 0.02, False)])
def test_cmd1_compares_the_two_fan_on_states(status, command, mismatch):
    """CMD-1 flags a command and a proven status that disagree on on/off: each side uses the same threshold."""
    sql, pandas = _hours("CMD-1", _cmd1(status, command))
    assert sql == pytest.approx(pandas, abs=0.02)
    assert (pandas > 0) == mismatch


def test_one_constant_in_both_engines():
    """FAN_ON_MIN is one number: pandas, the SQL runtime default, the run-proof threshold and the analytics fan filter."""
    defaults = json.loads((ROOT / "sql/fdd/runtime_defaults.json").read_text(encoding="utf-8"))
    proof = json.loads((ROOT / "sql/fdd/run_proof.json").read_text(encoding="utf-8"))
    assert FAN_ON_MIN == defaults["FAN_ON_MIN"] == proof["threshold"] == 0.05


def test_no_sql_rule_hard_codes_a_fan_threshold():
    """Every supply-fan comparison in a rule goes through {{FAN_ON_MIN}} (the tower fan roles are another equipment)."""
    bad = []
    for path in sorted((ROOT / "sql/fdd/postgres/rules").glob("*.sql")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("--", 1)[0]
            if re.search(r"supply_fan_(?:operating_status|command)\b[^,;]*?[<>]=?\s*\d", code):
                bad.append(f"{path.name}:{n}: {line.strip()}")
    assert not bad, "\n".join(bad)
