"""#1916: one fan-on test in SQL and pandas, checked with a fractional fan status and a fractional fan command.

The shared definition (``FAN_ON_MIN`` = 0.05, a fraction): the supply fan is on when its status is above it, else when its
command is above it, else (neither bound) UNKNOWN: not on, and a fan-gated rule does not assess the sample ("missing input is
unknown, never on or off", #1951). With neither point bound at all the rule is not assessed: SQL fault_hours NULL and
covered_hours 0, pandas SKIPPED_MISSING_ROLES. SQL took the status above 0.05 and the command above 0.5; pandas the status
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
    "status_only_command_unbound": (0.3, None, True),
    "neither_bound_proof_elsewhere": (None, None, False),   # operating_status stays 1: the run proof comes from elsewhere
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
        # the resolved run proof: the status, else the command, on its own scale (run_proof.json: own status, then command);
        # with neither bound it comes from elsewhere (a feeding unit), here 1
        r.update(operating_status=status if status is not None else command if command is not None else 1.0)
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
    if case == "neither_bound_proof_elsewhere" and rule in ("ECON-2", "TRIM-1"):
        on = True     # no fan test of their own: the run proof from elsewhere is the gate, so the fault shows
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


#: AHU-DUCTHI (#2001): the same gate as every fan-state rule where the fan state is known (status, else command); the duct
#: static pressure stands in only where neither fan point has a sample (the SQL ``fan_on IS NULL`` branch), never over a
#: proven-off fan (LBNL off-schedule hours: fan command 100 %, status 0, frozen static: SQL 0 h, pandas 62.75 h).
DUCTHI = dict(discharge_air_static_pressure=600.0, discharge_air_static_pressure_setpoint=250.0)
DUCTHI_CASES = {
    "status_0_command_1": (0.0, 1.0, False),
    "status_1_command_0": (1.0, 0.0, True),
    "status_null_command_0.3": (None, 0.3, True),
    "status_null_command_0": (None, 0.0, False),
    "status_0.3_command_null": (0.3, None, True),
    "neither_bound_pressure_stands_in": (None, None, True),
}


@pytest.mark.parametrize("case", sorted(DUCTHI_CASES))
def test_ahu_ducthi_gates_the_fan_like_sql(case):
    status, command, fault = DUCTHI_CASES[case]
    ds = _cmd1(status, command)
    rows = [dict(r, **DUCTHI) for r in ds.history]
    sql, pandas = _hours("AHU-DUCTHI", dataclasses.replace(ds, history=rows))
    assert sql == pytest.approx(pandas, abs=0.02), f"{case}: SQL {sql} h vs pandas {pandas} h"
    assert (pandas > 0) == fault, f"{case}: expected fault={fault}, pandas {pandas} h"


def test_ahu_ducthi_mixed_samples_per_sample():
    """A status with three hour gaps: known for an hour, then the samples fall back to the command, per sample, in both engines."""
    ds = _cmd1(None, None)
    rows = []
    for i, r in enumerate(ds.history):
        status = 0.0 if i % 48 < 12 else None
        command = 1.0
        rows.append(dict(r, **DUCTHI, supply_fan_operating_status=status, supply_fan_command=command, operating_status=1.0))
    sql, pandas = _hours("AHU-DUCTHI", dataclasses.replace(ds, history=rows))
    assert sql == pytest.approx(pandas, abs=0.02) and pandas > 0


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


# ---- neither fan point bound: the fan state is unknown, so no fan-gated rule assesses it (#1916, #1951) -------------------

def _fan_gated_sql_rules():
    """Every SQL rule whose expanded text carries the supply-fan CASE (status, else command).

    Scan ``load_rule_source`` output so ``{{> fan_on_else_*}}`` includes (#1943) still count.
    """
    import sys

    import yaml

    sys.path.insert(0, str(ROOT / "sql" / "fdd"))
    import render_rule  # noqa: E402

    reg = yaml.safe_load((ROOT / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))
    reg = reg["rules"] if isinstance(reg, dict) and "rules" in reg else reg
    out = []
    for r in reg:
        if r.get("sql_file"):
            text = render_rule.load_rule_source(r["sql_file"])
            if "supply_fan_operating_status" in text and "{{FAN_ON_MIN}}" in text:
                out.append(r["rule_id"])
    return sorted(out)


FAN_GATED = _fan_gated_sql_rules()
KNOWN_DIFFERENT = {d["rule"] for d in json.loads((ROOT / "open_fdd/data/parity_known_differences.json").read_text(encoding="utf-8"))["differences"]
                   if d["scope"] == "all"}


def _tot(rows):
    return sum(float(r.get("fault_hours") or 0.0) for r in rows)


@pytest.fixture(scope="module")
def inject_runs():
    """The inject dataset (every silent rule fires) with the fan bound, and with the supply-fan status and command NULL
    everywhere (operating_status kept: the run proof comes from elsewhere). SQL rows and the pandas twins of both."""
    from open_fdd.parity.dataset import INJECT_EQUIPS

    bound = generate(0, INJECT_EQUIPS, 2, "inject")
    rows = [dict(r, supply_fan_operating_status=None, supply_fan_command=None) for r in bound.history]
    neither = dataclasses.replace(bound, history=rows)
    out = {}
    for name, ds in (("bound", bound), ("neither", neither)):
        ad = DuckDBAdapter()
        ad.load(ds)
        try:
            sql = ad.run(FAN_GATED)
        finally:
            ad.close()
        assert ad.stats["errors"] == {}, ad.stats["errors"]
        out[name] = (sql, reference(ds, FAN_GATED))
    return out


@pytest.mark.parametrize("rule", FAN_GATED)
def test_neither_fan_point_bound_sql_equals_pandas(rule, inject_runs):
    """SQL == pandas per equipment with both fan points NULL: the same fault hours where both assess, and no SQL fault
    hours where pandas does not assess."""
    sql, pandas = inject_runs["neither"]
    by_equip = {r["equipment_id"]: r for r in sql[rule]}
    bad = []
    for equip, ref in pandas[rule].items():
        row = by_equip.get(equip) or {}
        got, want = row.get("fault_hours"), ref["pandas"]
        if want is None:
            if got:
                bad.append(f"{rule}/{equip}: pandas {ref['status']}, SQL {got} h")
        elif got is None or abs(float(got) - float(want)) > 0.02:
            bad.append(f"{rule}/{equip}: SQL {got} h vs pandas {want} h")
    if bad and rule in KNOWN_DIFFERENT:
        pytest.skip(f"{rule} is a listed known difference (parity_known_differences.json), unrelated to the fan: {bad[0]}")
    assert not bad, "; ".join(bad)


def test_the_fan_state_rules_are_not_assessed_without_a_fan_point(inject_runs):
    """Every rule of FAN_STATE_RULES that faults with the fan bound reports no assessment with neither point bound:
    SQL fault_hours NULL and covered_hours 0, pandas SKIPPED_MISSING_ROLES (never a PASS, never an assumed-on fault)."""
    from open_fdd.rules.cookbook_catalog import FAN_STATE_RULES
    from open_fdd.parity.pandas_ref import PANDAS_ID

    bound_sql, _ = inject_runs["bound"]
    neither_sql, neither_pandas = inject_runs["neither"]
    gated = [r for r in FAN_GATED if PANDAS_ID.get(r, r) in FAN_STATE_RULES]
    assert len(gated) == len(FAN_STATE_RULES), sorted(set(FAN_STATE_RULES) - {PANDAS_ID.get(r, r) for r in gated})
    assert sum(_tot(bound_sql[r]) > 0 for r in gated) >= 15      # the check is not vacuous: they do fault with a fan bound
    for rule in gated:
        if rule == "PID-HUNT-1":    # without a fan point it runs on the resolved run proof (test_history_align.py)
            continue
        for row in neither_sql[rule]:
            assert row["fault_hours"] is None and not row["covered_hours"], f"{rule}: SQL assessed with no fan point: {row}"
        for equip, ref in neither_pandas[rule].items():
            assert ref["pandas"] is None and ref["status"] == "SKIPPED_MISSING_ROLES", f"{rule}/{equip}: pandas {ref}"


def test_a_sample_with_no_fan_state_is_not_assessed_in_either_engine():
    """Per sample: the fan points are NULL for the first hour of a held fault and bound after it; SQL == pandas, and the
    unknown hour adds no fault hours (it is neither on nor off)."""
    for rule in ("FC7", "ECON-1"):
        ds = _dataset(rule, 1.0, None)
        rows = ds.history
        for r in rows[:12]:
            r.update(supply_fan_operating_status=None, supply_fan_command=None)
        sql, pandas = _hours(rule, ds)
        assert sql == pytest.approx(pandas, abs=0.02), f"{rule}: SQL {sql} h vs pandas {pandas} h"
        full_sql, full_pandas = _hours(rule, _dataset(rule, 1.0, None))
        assert sql < full_sql and pandas < full_pandas, f"{rule}: the unknown hour is still assessed ({sql} vs {full_sql})"


# ---- the role contracts of OA-1 and FC6, and ECON-2's own gate (Grok review 10, #1984) --------------------------------------

def _basic_4x3(**fan):
    """The basic 4x3 parity data with the supply-fan columns overwritten (operating_status kept: the run proof)."""
    ds = generate(0, 4, 3, "basic")
    return dataclasses.replace(ds, history=[dict(r, **fan) for r in ds.history])


def _total(rule, ds):
    ad = DuckDBAdapter()
    ad.load(ds)
    try:
        sql = ad.run([rule])
    finally:
        ad.close()
    assert ad.stats["errors"] == {}, ad.stats["errors"]
    ref = reference(ds, [rule])[rule]
    sql_h = sum(float(r.get("fault_hours") or 0.0) for r in sql[rule])
    pandas_h = [v["pandas"] for v in ref.values()]
    return sql_h, (None if all(h is None for h in pandas_h) else sum(h or 0.0 for h in pandas_h)), {v["status"] for v in ref.values()}


def test_oa1_does_not_require_a_fan_role():
    """OA-1 lists no fan role as required in the registry or in pandas: the fan state is FAN_STATE_RULES, as FC2 to FC5."""
    import yaml
    from open_fdd.rules.cookbook_catalog import RULES as COOKBOOK_RULES

    reg = yaml.safe_load((ROOT / "sql/fdd/registry.yaml").read_text(encoding="utf-8"))
    reg = reg["rules"] if isinstance(reg, dict) and "rules" in reg else reg
    row = next(r for r in reg if r["rule_id"] == "OA-1")
    assert not [x for x in row["required_roles"] if x.startswith("supply_fan")]
    assert len(row["optional_roles"]) == len(set(row["optional_roles"]))
    rule = next(r for r in COOKBOOK_RULES if r.id == "OA-1")
    assert not [x for x in rule.required_roles if x.startswith("supply_fan")]


def test_oa1_command_without_status_is_assessed_in_both_engines():
    """Repro (review 10): command 0.3, status NULL. pandas used to skip as SKIPPED_MISSING_ROLES (SQL 3.33 h).

    Those hours were the min-OA damper false alarm (#1999); with the damper gate they are 0 h, and both engines
    still assess the rule (PASS), not SKIPPED_MISSING_ROLES.
    """
    sql, pandas, status = _total("OA-1", _basic_4x3(supply_fan_operating_status=None, supply_fan_command=0.3))
    assert pandas is not None and "PASS" in status, (sql, pandas, status)
    assert sql == pytest.approx(0.0, abs=0.02)
    assert sql == pytest.approx(pandas, abs=0.02)
    assert "SKIPPED_MISSING_ROLES" not in status


def test_fc6_without_a_command_is_skipped_in_pandas():
    """Repro (review 10): a status with the command NULL on every row: pandas ran FC6 (82.17 h) while SQL had 0 h. FC6 requires
    the command, so pandas skips it and SQL reports no fault."""
    sql, pandas, status = _total("FC6", _basic_4x3(supply_fan_operating_status=1.0, supply_fan_command=None))
    assert sql == 0.0 and pandas is None, (sql, pandas)
    assert status == {"SKIPPED_MISSING_ROLES"}


@pytest.mark.parametrize("status,command", [(None, 0.3), (0.3, None), (0.3, 0.0), (None, 0.3)])
def test_econ2_agrees_for_a_fan_at_a_fraction(status, command):
    """ECON-2 has no fan test of its own: SQL gates on the resolved run proof, pandas on the operational gate; with the run
    proof resolved from the same fan point (operating_status kept as the dataset), the two agree for a fractional fan."""
    sql, pandas, _ = _total("ECON-2", _basic_4x3(supply_fan_operating_status=status, supply_fan_command=command))
    assert sql > 0 and pandas is not None
    assert sql == pytest.approx(pandas, abs=0.02)


def test_econ2_consistent_frame_pins_43_hours():
    """#1984: ECON-2 on basic 4×3 with fan status NULL and run proof from command (> FAN_ON_MIN → 1, else 0): SQL == pandas.

    Pin is 43.0 h at ``GENERATOR_VERSION`` 17 with release-style OA dampers and dominant-valve exclusivity (#1969 /
    #2056). The earlier 19.0 h pin came from load-gated 18 % minimum OA (#2056 Grok); restore release economizer hours."""
    ds = generate(0, 4, 3, "basic")
    rows = []
    for r in ds.history:
        cmd = r.get("supply_fan_command")
        proof = None if cmd is None else (1.0 if cmd > FAN_ON_MIN else 0.0)
        rows.append(dict(r, supply_fan_operating_status=None, operating_status=proof))
    sql, pandas, _ = _total("ECON-2", dataclasses.replace(ds, history=rows))
    assert sql == pytest.approx(43.0, abs=0.01)
    assert pandas == pytest.approx(43.0, abs=0.01)
