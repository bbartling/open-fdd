"""The ``inject`` profile makes the rules that ``basic`` never trips fire in both engines (#1854).

On ``basic`` those rules have 0 fault hours in SQL and in pandas, so a pandas == SQL match proves nothing for them. ``inject``
(``open_fdd.parity.dataset``, 4 units x 2 days) adds one short window per rule: the inputs of the rule's SQL condition, with
the fan or pump proven on, for longer than the confirm time. The values are unambiguous for both engines (a pump command of
1.0, coil temperatures with in > out), so this measures agreement, not the open gaps (#1906-#1916).

* the SQL leg runs the pack only (a few seconds): every target rule has fault hours;
* the full leg adds the pandas twins of all rules (minutes): no unlisted divergence, and every target fires in pandas too.
  Set ``OPENFDD_PARITY_SLOW=1`` to run it (the heavy parity lanes do); topic-PR CI skips it.
"""
from __future__ import annotations

import os

import pytest

import harness as h
from open_fdd.parity import Policy, generate
from open_fdd.parity.dataset import INJECT_EQUIPS, inject_rules

#: the rules with 0 fault hours in both engines on the basic 2 x 7 dataset (the "No fault" cells of the parity notebooks)
TARGETS = ("AHU-DUCTHI", "AHU-CLG-VLV-POS", "AHU-HTG-VLV-POS", "AHU-OA-DMP-POS", "CHW-3", "CHW-4", "CW-OPT-1", "ECON-5", "ECON-6",
           "FC13-SAT-HIGH", "FC15", "FC4", "FCU-CLG-COIL", "FCU-CO2-DAMPER", "FCU-DAMPER-POS", "FCU-DEADBAND", "FCU-SENSOR-NULL",
           "FCU-VALVE-PASS-HTG", "FILTER-LOAD", "PID-HUNT-1", "SCHED-247",
           "SHORT-CYCLE", "SV-SPIKE", "SV-STALE", "TRIM-1", "VAV-3", "VAV-4", "VAV-REHEAT-LEAK", "WX-1", "XS-CLIP", "XS-COPY", "ZONE-CO2-HI",
           "ZONE-RH", "ZONE-TEMP-SP")
SQL_ONLY: set[str] = set()   # targets without a pandas twin (none today); they only need SQL hours


@pytest.fixture(scope="module")
def sql_data(tmp_path_factory):
    d = h.run_sql(equips=INJECT_EQUIPS, days=2, out=tmp_path_factory.mktemp("inject") / "sql.json", profile="inject")
    assert not d["errors"], d["errors"]
    return d


def _sql_hours(data: dict, rule: str) -> float:
    return sum(float(r.get("fault_hours") or 0.0) for r in data["results"][h.DEFAULT_ENGINE][rule])


def test_targets_are_the_injected_rules():
    assert inject_rules() == tuple(sorted(TARGETS))


def test_inject_needs_four_units_and_two_days():
    with pytest.raises(ValueError, match="inject profile needs"):
        generate(0, 3, 2, "inject")
    with pytest.raises(ValueError, match="inject profile needs"):
        generate(0, 4, 1, "inject")


def test_inject_leaves_the_basic_rows_outside_its_windows_alone():
    base, inj = generate(0, 4, 2, "basic"), generate(0, 4, 2, "inject")
    assert len(base.history) == len(inj.history) and len(inj.meta["inject"]["windows"]) == 31
    # AHU-2 (the sick unit) carries no window: its rows are the basic rows
    assert [r for r in base.history if r["equipment_id"] == "AHU-2"] == [r for r in inj.history if r["equipment_id"] == "AHU-2"]
    assert inj.history_columns == base.history_columns


def test_every_target_rule_fires_in_sql(sql_data):
    silent = [r for r in TARGETS if not _sql_hours(sql_data, r) > 0]
    assert not silent, f"no SQL fault hours on the inject profile: {silent}"


@pytest.mark.skipif(os.environ.get("OPENFDD_PARITY_SLOW") != "1", reason="minutes of pandas; OPENFDD_PARITY_SLOW=1 runs it")
def test_pandas_equals_sql_and_every_target_fires_in_both(sql_data):
    report = h.compare(sql_data, policy=Policy.default(stress=False))
    verdict = report["verdict"]
    assert not verdict.unexpected_rules, f"MISMATCH on inject: {verdict.unexpected_rules}"
    assert not verdict.proof_mismatches and not verdict.active_hours_mismatches, (verdict.proof_mismatches, verdict.active_hours_mismatches)
    ref = report["reference"]
    for rule in TARGETS:
        assert _sql_hours(sql_data, rule) > 0, rule
        if rule in SQL_ONLY:
            continue
        pandas_h = sum(v["pandas"] or 0.0 for v in ref[rule].values())
        assert pandas_h > 0, f"{rule}: SQL fires ({_sql_hours(sql_data, rule):.3f} h) but pandas has 0 h"
