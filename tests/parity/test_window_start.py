"""A window can open in the middle of a fault, and samples can be unevenly spaced: pandas == SQL in both.

The other parity runs start at midnight with the fan off and mostly step evenly, so they hide a twin that counts the first sample
of a window as a fan start, or that counts samples where the SQL counts seconds.
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sql" / "fdd"))

import render_rule  # noqa: E402
from adapters import DuckDBAdapter  # noqa: E402
from open_fdd.parity import Policy, compare, expected_identities_from_dataset, generate  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

FAN_RESTART_RULES = ["FC1", "FC2", "FC3", "FC5", "FC6", "FC7", "FC8", "FC9", "FC10", "FC11", "FC12", "FC13-SAT-HIGH", "FC14", "FC15"]


def _both(ds, rules, setting=None):
    adapter = DuckDBAdapter()
    adapter.load(ds)
    try:
        rows = adapter.run(rules, {r: render_rule.render(r, ds.step_seconds, setting or {}) for r in rules})
    finally:
        adapter.close()
    assert adapter.stats["errors"] == {}, adapter.stats["errors"]
    return rows, reference(ds, rules, params=setting)


def _assert_same(ds, rules, setting=None):
    rows, pandas = _both(ds, rules, setting)
    identities = expected_identities_from_dataset(ds)
    wrong = {}
    for rule in rules:
        if not compare({rule: rows[rule]}, {rule: pandas[rule]}, Policy.default(profile=ds.profile), expected_identities=identities).ok:
            sql = {r["equipment_id"]: r.get("fault_hours") for r in rows[rule]}
            wrong[rule] = {e: (x["pandas"], sql.get(e)) for e, x in pandas[rule].items()}
    assert not wrong, f"{{rule: {{equipment: (pandas h, SQL h)}}}}: {wrong}"
    return rows


@pytest.fixture(scope="module")
def two_days():
    return generate(0, 4, 2, "inject")


@pytest.mark.parametrize("start_h", [4, 10, 13, 19, 28, 34, 37, 43])
def test_a_window_that_opens_inside_a_fault(two_days, start_h):
    times = sorted({r["ts"] for r in two_days.history})
    first = times[start_h * 12 + 4]
    ds = dataclasses.replace(two_days, history=[r for r in two_days.history if first <= r["ts"] <= first + 10 * 3600 * 1000])
    _assert_same(ds, FAN_RESTART_RULES)


#: rules whose SQL has no startup holdoff: a delay in the twin shows only when the step is shorter than the delay
NO_HOLDOFF_RULES = ["AHU-SIMUL", "CHW-2", "CHW-4", "DMP-1", "FC1", "FC2", "FC4", "FC10", "FC11", "FC12", "FC13-SAT-HIGH", "FC14", "FC15",
                    "PID-HUNT-1", "RESET-1", "TRIM-1", "VAV-3", "VAV-4", "VAV-5", "VAV-7", "VLV-1"]


def test_one_minute_samples():
    _assert_same(generate(0, 4, 2, "inject", step_seconds=60), FAN_RESTART_RULES + [r for r in NO_HOLDOFF_RULES if r not in FAN_RESTART_RULES])


def test_a_twin_has_a_startup_delay_only_when_its_sql_has_one():
    from open_fdd.rules.operational_gate import RULE_GATES

    for rule in NO_HOLDOFF_RULES:
        assert RULE_GATES[{"FC13-SAT-HIGH": "FC13"}.get(rule, rule)].startup_delay_seconds == 0, rule


@pytest.mark.parametrize("seed", [0, 2, 3])          # seed 1 has no VAV-4 fault to compare
def test_vav4_sustain_counts_seconds_not_samples(seed):
    """18 samples of five minutes are not always 1.5 h: on the edge profile they can be one second short."""
    ds = generate(seed, 4, 2, "edge")
    rows = _assert_same(ds, ["VAV-4"], {"full_open_pct": 80})
    assert any((r.get("fault_hours") or 0) > 0 for r in rows["VAV-4"])


def test_fc15_setting_at_its_maximum_on_uneven_samples():
    _assert_same(generate(0, 4, 3, "edge"), ["FC15"], {"htg_on_min": 100})


def test_econ2_without_a_proven_on_sample_has_no_result():
    ds = generate(0, 2, 1, "basic")
    history = [{**r, "operating_status": 0.0, "supply_fan_operating_status": 1.0, "supply_fan_command": 1.0} for r in ds.history]
    rows, pandas = _both(dataclasses.replace(ds, history=history), ["ECON-2"])
    assert [r["fault_hours"] for r in rows["ECON-2"]] == [None, None]
    assert {x["status"] for x in pandas["ECON-2"].values()} == {"SKIPPED_EQUIPMENT_OFF"}
