"""#2123: strict parity comparator — row identity before aggregation, adversarial mutations.

Every comparison mode (pandas ``compare``, SQL ``engines_disagree``, analytics ``compare_frames``,
native Timescale threshold-tie gate) must fail on removed, duplicated, altered, or invented rows.
Tolerances and golden counts are unchanged. Repeated sensor bindings (distinct ``series_id``, same
Haystack role) stay legitimate.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "parity"))

from stress import engines_disagree  # noqa: E402
from open_fdd.parity.analytics_leg import TOL_ABS, compare_frames  # noqa: E402
from open_fdd.parity.policy import (  # noqa: E402
    Policy,
    catalog_requires_physical_row,
    compare,
    expected_identities_from_bindings,
    expected_identities_from_dataset,
    inspect_timeline_rows,
    native_timescale_pandas_ok,
    sql_result_key,
    structural_failures,
    timeline_parity_failures,
)

SQL_ENGINES = ("duckdb", "duckdb-py", "postgres", "timescale", "datafusion")
ENGINE_PAIRS = [(a, b) for a in SQL_ENGINES for b in SQL_ENGINES if a != b]

REF = {"FC1": {"AHU-1": {"pandas": 1.0, "status": "FAULT"}}}
MATCHING = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0}]}
# Codex repro: same equipment, 111 h then 1 h. Last-write-wins would keep 1 h and pass pandas.
CONFLICTING = {"FC1": [
    {"equipment_id": "AHU-1", "fault_hours": 111.0},
    {"equipment_id": "AHU-1", "fault_hours": 1.0},
]}


def _clean():
    return compare(MATCHING, REF, Policy())


def test_strict_is_the_release_qualification_default():
    assert Policy().strict is True and Policy.default().strict is True
    assert _clean().ok and not _clean().row_set_mismatches


def test_codex_equipment_only_junk_series_id_fails_before_reduction():
    """Contract identity is equipment_id for FC1. Extra series_id must not split the 111 h vs 1 h pair."""
    sql = {"FC1": [
        {"equipment_id": "AHU-1", "fault_hours": 111.0, "series_id": "junk", "covered_hours": 8},
        {"equipment_id": "AHU-1", "fault_hours": 1.0, "covered_hours": 8},
    ]}
    v = compare(sql, REF, Policy())
    assert not v.ok
    assert v.unexpected_dimensions
    assert v.conflicting_rows
    assert v.row_set_mismatches
    assert v.per_rule["FC1"]["AHU-1"]["sql"] == 1.0


def test_codex_conflicting_duplicate_fails_before_aggregation():
    v = compare(CONFLICTING, REF, Policy())
    assert not v.ok
    assert v.conflicting_rows
    assert any("conflicting duplicate identity" in line for line in v.row_set_mismatches)
    d = v.to_dict()
    assert d["ok"] is False and d["conflicting_rows"] == v.conflicting_rows
    json.dumps(d)
    # last-write-wins hours still look like a match; identity fails first
    assert v.per_rule["FC1"]["AHU-1"]["sql"] == 1.0
    assert v.matched == 1 and v.unexpected == 0


def test_identical_duplicate_identity_fails_even_when_hours_match():
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0},
                   {"equipment_id": "AHU-1", "fault_hours": 1.0}]}
    v = compare(sql, REF, Policy())
    assert not v.ok and v.duplicate_identities and not v.conflicting_rows


def test_remove_row_fails():
    v = compare({"FC1": []}, REF, Policy())
    assert not v.ok
    assert v.missing_rows == ["FC1/AHU-1: missing SQL row"]
    assert "FC1/AHU-1: pandas FAULT, SQL returned no row" in v.proof_mismatches


def test_invent_equipment_row_fails():
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0},
                   {"equipment_id": "AHU-99", "fault_hours": 0.0}]}
    v = compare(sql, REF, Policy())
    assert not v.ok
    assert v.invented_rows == ["FC1/AHU-99: invented SQL row"]


def test_invent_rule_id_fails():
    sql = {**MATCHING, "NOPE": [{"equipment_id": "AHU-1", "fault_hours": 0.0}]}
    v = compare(sql, REF, Policy())
    assert not v.ok
    assert "NOPE: unexpected rule id" in v.invented_rows


def test_alter_hours_fails():
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 99.0}]}
    v = compare(sql, REF, Policy())
    assert not v.ok and "FC1" in v.unexpected_rules and not v.row_set_mismatches


def test_wrong_assessment_status_fails():
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0, "assessment": "skipped"}]}
    v = compare(sql, REF, Policy())
    assert not v.ok and v.proof_mismatches


def test_null_hours_for_assessed_equipment_fails():
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": None}]}
    v = compare(sql, REF, Policy())
    assert not v.ok
    assert v.proof_mismatches == ["FC1/AHU-1: pandas FAULT, SQL fault_hours NULL"]
    assert not v.missing_rows  # the row is present; null semantics are a proof mismatch


def test_strict_false_still_reports_but_last_write_wins_hours_can_pass():
    v = compare(CONFLICTING, REF, Policy(strict=False))
    assert v.conflicting_rows and v.row_set_mismatches
    assert v.ok  # qualification never uses strict=False


SAT_A = {"equipment_id": "AHU-1", "series_id": "sat-a", "sensor_role": "discharge_air_temperature",
         "fault_hours": 1.0, "covered_hours": 8.0}
SAT_B = {"equipment_id": "AHU-1", "series_id": "sat-b", "sensor_role": "discharge_air_temperature",
         "fault_hours": 1.0, "covered_hours": 8.0}
SAT_BINDINGS = [
    {"equipment_id": "AHU-1", "series_id": "sat-a", "sensor_role": "discharge_air_temperature"},
    {"equipment_id": "AHU-1", "series_id": "sat-b", "sensor_role": "discharge_air_temperature"},
]
SAT_EXPECTED = {"SV-RANGE": expected_identities_from_bindings(SAT_BINDINGS, "SV-RANGE")}
SAT_REF = {"SV-RANGE": {"AHU-1": {"pandas": 1.0, "status": "FAULT",
                                  "pandas_sensor_fault_hours": {"discharge_air_temperature": 1.0}}}}


def test_repeated_sensor_bindings_pass_strict_compare():
    assert sql_result_key(SAT_A, "SV-RANGE") != sql_result_key(SAT_B, "SV-RANGE")
    v = compare({"SV-RANGE": [SAT_A, SAT_B]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert v.ok and not v.duplicate_identities and not v.row_set_mismatches


def test_sensor_coverage_below_fault_hours_fails_before_reduction():
    """Per-series coverage must contain fault hours before role-max aggregation drops the denominator."""
    short = {**SAT_A, "covered_hours": 0.5}
    v = compare({"SV-RANGE": [short, SAT_B]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert not v.ok
    assert any("sat-a" in line and "covered_hours" in line for line in structural_failures(v)), (
        v.to_dict())
    skip = {**SAT_A, "fault_hours": None, "covered_hours": 0.0}
    ok = compare({"SV-RANGE": [skip, SAT_B]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert ok.ok, ok.to_dict()


def test_drop_repeated_sensor_binding_fails():
    v = compare({"SV-RANGE": [SAT_A]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert not v.ok
    assert any("sat-b" in line for line in v.missing_rows)


def test_fabricated_sensor_series_fails():
    fake = {**SAT_B, "series_id": "sat-forged"}
    v = compare({"SV-RANGE": [SAT_A, fake]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert not v.ok
    assert any("sat-forged" in line for line in v.invented_rows)
    assert any("sat-b" in line for line in v.missing_rows)


def test_blank_series_id_fails():
    blank = {**SAT_A, "series_id": ""}
    v = compare({"SV-RANGE": [blank]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert not v.ok
    assert any("blank series_id" in line for line in v.missing_rows)


def test_duplicate_sensor_series_identity_fails():
    row = {"equipment_id": "AHU-1", "series_id": "sat-a", "sensor_role": "discharge_air_temperature",
           "fault_hours": 1.0, "covered_hours": 8.0}
    ref = {"SV-RANGE": {"AHU-1": {"pandas": 1.0, "status": "FAULT",
                                  "pandas_sensor_fault_hours": {"discharge_air_temperature": 1.0}}}}
    v = compare({"SV-RANGE": [row, dict(row)]}, ref, Policy(),
                expected_identities={"SV-RANGE": {sql_result_key(row, "SV-RANGE")}})
    assert not v.ok and v.duplicate_identities


@pytest.mark.parametrize("left,right", ENGINE_PAIRS)
@pytest.mark.parametrize("mutation,expect", [
    ("remove", "row keys differ"),
    ("duplicate", "duplicate key"),
    ("alter", "1.0 vs 99.0"),
    ("invent", "row keys differ"),
    ("conflict", "duplicate key"),
])
def test_engines_disagree_fails_on_adversarial_rows(left, right, mutation, expect):
    good = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0}]}
    bad = {"FC1": [dict(r) for r in good["FC1"]]}
    if mutation == "remove":
        bad["FC1"] = []
    elif mutation == "duplicate":
        bad["FC1"].append(dict(bad["FC1"][0]))
    elif mutation == "alter":
        bad["FC1"][0]["fault_hours"] = 99.0
    elif mutation == "invent":
        bad["FC1"].append({"equipment_id": "AHU-99", "fault_hours": 0.0})
    else:
        bad["FC1"] = [{"equipment_id": "AHU-1", "fault_hours": 111.0},
                      {"equipment_id": "AHU-1", "fault_hours": 1.0}]
    lines = engines_disagree({left: good, right: bad}, other=right, ref_engine=left)
    assert lines, (left, right, mutation, lines)
    assert any(expect in line for line in lines), (left, right, mutation, lines)


@pytest.mark.parametrize("mutation", ["remove", "duplicate", "alter", "invent"])
def test_analytics_compare_frames_fails_on_adversarial_rows(mutation):
    good = pd.DataFrame({"k": [1, 2], "v": [1.0, 2.0]})
    if mutation == "remove":
        other = good.iloc[:1]
    elif mutation == "duplicate":
        other = pd.concat([good, good.iloc[[0]]], ignore_index=True)
    elif mutation == "alter":
        other = good.assign(v=[1.0, 99.0])
    else:
        other = pd.DataFrame({"k": [1, 99], "v": [1.0, 2.0]})
    assert compare_frames(good, good, ["k"], None, TOL_ABS) == []
    bad = compare_frames(other, good, ["k"], None, TOL_ABS)
    assert bad, (mutation, bad)


def test_native_timescale_threshold_tie_cannot_mask_denominator_failure():
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0, "covered_hours": 8.0, "active_hours": 8.0}]}
    ref = {"FC1": {"AHU-1": {"pandas": 1.0, "status": "FAULT", "active_samples": 96, "active_hours": 8.0}}}
    ref_v = compare(sql, ref, Policy())
    assert ref_v.ok
    for field, value in (("active_hours", None), ("active_hours", float("nan")),
                         ("covered_hours", -100.0), ("covered_hours", None), ("covered_hours", 0),
                         ("covered_hours", 1)):
        bad = copy.deepcopy(sql)
        bad["FC1"][0][field] = value
        ts_v = compare(bad, ref, Policy(known={"FC1": "tie"}, pins={"FC1": {"hours": 0.0, "tol": 0.01}}))
        assert not ts_v.ok and ts_v.active_hours_mismatches, (field, value)
        ok, gate = native_timescale_pandas_ok(ref_v, ts_v, ["FC1: threshold tie"])
        assert ok is False
        assert gate["structural_failures"]
    omitted = copy.deepcopy(sql)
    del omitted["FC1"][0]["covered_hours"]
    ts_omit = compare(omitted, ref, Policy(known={"FC1": "tie"}, pins={"FC1": {"hours": 0.0, "tol": 0.01}}))
    assert not ts_omit.ok
    assert any("covered_hours" in line for line in structural_failures(ts_omit))
    ok_omit, gate_omit = native_timescale_pandas_ok(ref_v, ts_omit, ["FC1: threshold tie"])
    assert ok_omit is False
    assert gate_omit["structural_failures"]


def test_native_timescale_threshold_tie_cannot_mask_structural_failure():
    ref_v = compare(MATCHING, REF, Policy())
    ts_v = compare(CONFLICTING, REF, Policy())
    assert ref_v.ok and not ts_v.ok
    tie_lines = ["FC1.('AHU-1', '', '').fault_hours: 111.0 vs 1.0"]
    ok, gate = native_timescale_pandas_ok(ref_v, ts_v, tie_lines)
    assert ok is False
    assert gate["structural_failures"]
    assert structural_failures(ts_v) == gate["structural_failures"]
    # a clean Timescale verdict with only a named pin-violation on a tie rule still passes the gate
    clean = compare(MATCHING, REF, Policy(known={"FC1": "tie"}, pins={"FC1": {"hours": 0.0, "tol": 0.01}}))
    tied = compare({"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0}]}, REF,
                   Policy(known={"FC1": "tie"}, pins={"FC1": {"hours": 0.5, "tol": 0.01}}))
    assert tied.pin_violations and not structural_failures(tied)
    ok_tie, gate_tie = native_timescale_pandas_ok(clean, tied, ["FC1: threshold tie"])
    assert ok_tie is True
    assert gate_tie["pin_violations_threshold_ties"] == tied.pin_violations


def test_timeline_duplicate_timestamp_fails():
    rows = [
        {"equipment_id": "AHU-1", "series_id": "s", "ts_epoch": 1, "confirmed": 1, "held_seconds": 300},
        {"equipment_id": "AHU-1", "series_id": "s", "ts_epoch": 1, "confirmed": 0, "held_seconds": 300},
    ]
    bad = inspect_timeline_rows(rows, "FC1")
    assert bad and "conflicting duplicate timeline identity" in bad[0]
    ok_rows = [
        {"equipment_id": "AHU-1", "series_id": "s", "ts_epoch": 1, "confirmed": 1, "held_seconds": 300},
        {"equipment_id": "AHU-1", "series_id": "s", "ts_epoch": 2, "confirmed": 0, "held_seconds": 300},
    ]
    assert inspect_timeline_rows(ok_rows, "FC1") == []


def test_mutated_timeline_fails_compare_and_release_helper():
    """inspect_timeline_rows is on the compare() path; a mutated lane is a nonzero failure."""
    dup = [
        {"equipment_id": "AHU-1", "series_id": "s", "ts_epoch": 1, "confirmed": 1, "held_seconds": 3600},
        {"equipment_id": "AHU-1", "series_id": "s", "ts_epoch": 1, "confirmed": 1, "held_seconds": 3600},
    ]
    v = compare(MATCHING, REF, Policy(), timelines={"FC1": dup})
    assert not v.ok and v.row_set_mismatches
    assert any("duplicate timeline identity" in line for line in v.row_set_mismatches)
    summary = [{"equipment_id": "AHU-1", "series_id": "s", "fault_hours": 1.0}]
    bad = timeline_parity_failures("FC1", dup, summary)
    assert bad, bad


def test_null_covered_hours_on_util_metrics_is_not_a_denominator_failure():
    """UTIL-* declare covered_hours but SQL leaves it null; that is not negative coverage."""
    sql = {"UTIL-INTERVAL": [{"equipment_id": "__UTIL_INTERVAL__", "fault_hours": 0.0, "covered_hours": None}]}
    ref = {"UTIL-INTERVAL": {"__UTIL_INTERVAL__": {"pandas": 0.0, "status": "PASS"}}}
    v = compare(sql, ref, Policy())
    assert v.ok, v.to_dict()
    assert not v.active_hours_mismatches
    omitted = {"UTIL-INTERVAL": [{"equipment_id": "__UTIL_INTERVAL__", "fault_hours": 0.0, "fault_pct": 0.0}]}
    v_omit = compare(omitted, ref, Policy())
    assert v_omit.ok, v_omit.to_dict()
    assert not v_omit.active_hours_mismatches
    assert not v_omit.missing_rows


def test_hours_only_fixture_is_compatibility_not_full_release_output():
    """Identity + fault_hours fixtures stay valid. Full catalog output cannot omit covered_hours."""
    assert compare(MATCHING, REF, Policy()).ok
    release = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0, "covered_hours": 8.0,
                        "active_hours": 8.0, "fault_pct": 12.5}]}
    ref = {"FC1": {"AHU-1": {"pandas": 1.0, "status": "FAULT", "active_samples": 96, "active_hours": 8.0}}}
    assert compare(release, ref, Policy()).ok
    omitted = copy.deepcopy(release)
    del omitted["FC1"][0]["covered_hours"]
    v = compare(omitted, ref, Policy())
    assert not v.ok
    assert any("AHU-1" in line and "covered_hours" in line for line in structural_failures(v))


def test_synthetic_null_active_hours_and_negative_coverage_fail():
    """Catalog FC1 denominators: missing/nonfinite active_hours and negative coverage fail before subtract."""
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0, "covered_hours": 8.0, "active_hours": 8.0}]}
    ref = {"FC1": {"AHU-1": {"pandas": 1.0, "status": "FAULT", "active_samples": 96, "active_hours": 8.0}}}
    assert compare(sql, ref, Policy()).ok
    for blank in (None, float("nan"), math.inf):
        bad = copy.deepcopy(sql)
        bad["FC1"][0]["active_hours"] = blank
        v = compare(bad, ref, Policy())
        assert not v.ok and v.active_hours_mismatches
    neg = copy.deepcopy(sql)
    neg["FC1"][0]["covered_hours"] = -100.0
    v_neg = compare(neg, ref, Policy())
    assert not v_neg.ok
    assert any("covered_hours" in line and "negative" in line for line in v_neg.active_hours_mismatches)
    skip = {"FC1": [{"equipment_id": "AHU-4", "fault_hours": None, "covered_hours": 0.0}]}
    skip_ref = {"FC1": {"AHU-4": {"pandas": None, "status": "SKIPPED_NO_RUN_PROOF"}}}
    assert compare(skip, skip_ref, Policy()).ok


def test_catalog_skip_row_absence_fails_strict_not_no_run_proof_agreement():
    """FC1 skip contract is a physical NULL-hours row. Dropping it is not SKIPPED agreement."""
    sql = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0}]}
    ref = {"FC1": {
        "AHU-1": {"pandas": 1.0, "status": "FAULT"},
        "AHU-4": {"pandas": None, "status": "SKIPPED_NO_RUN_PROOF"},
    }}
    v = compare(sql, ref, Policy())
    assert not v.ok
    assert v.row_set_mismatches
    assert any("AHU-4" in line for line in v.missing_rows)
    assert "AHU-4" not in (v.no_run_proof.get("FC1") or [])
    present = {"FC1": [
        {"equipment_id": "AHU-1", "fault_hours": 1.0},
        {"equipment_id": "AHU-4", "fault_hours": None, "covered_hours": 0.0},
    ]}
    assert compare(present, ref, Policy()).ok
    compat = compare(sql, ref, Policy(strict=False))
    assert compat.missing_rows and compat.ok
    assert compat.no_run_proof == {"FC1": ["AHU-4"]}


def _inject_fc1_duckdb():
    """generate(0,4,3,'inject') DuckDB FC1 + pandas ref, same setup Codex used."""
    pytest.importorskip("duckdb")
    from adapters import DuckDBAdapter
    from open_fdd.parity import generate, reference

    ds = generate(0, 4, 3, "inject")
    adapter = DuckDBAdapter()
    adapter.load(ds)
    try:
        sql = adapter.run(["FC1"])
    finally:
        adapter.close()
    ref = reference(ds, rules=["FC1"])
    policy = Policy.default("inject", stress=True)
    expected = expected_identities_from_dataset(ds)
    return sql, ref, policy, expected


def test_codex_drop_ahu4_skip_row_fails_on_inject_fixture():
    """Real DuckDB inject 4x3: dropping AHU-4 (SKIPPED_NO_RUN_PROOF) must fail strict compare."""
    sql, ref, policy, expected = _inject_fc1_duckdb()
    assert ref["FC1"]["AHU-4"]["status"] == "SKIPPED_NO_RUN_PROOF"
    control = compare(sql, ref, policy, expected_identities=expected)
    assert control.ok, control.to_dict()
    assert len(sql["FC1"]) == 4
    dropped = {"FC1": [r for r in sql["FC1"] if r["equipment_id"] != "AHU-4"]}
    assert len(dropped["FC1"]) == 3
    v = compare(dropped, ref, policy, expected_identities=expected)
    assert not v.ok
    assert v.row_set_mismatches
    assert any("AHU-4" in line for line in v.missing_rows)
    assert "AHU-4" not in (v.no_run_proof.get("FC1") or [])


def test_codex_null_or_nan_active_hours_fails_on_inject_fixture():
    """Assessed FC1 with a declared active_hours field: None/NaN is not agreement with 56.75 h."""
    sql, ref, policy, expected = _inject_fc1_duckdb()
    control = compare(sql, ref, policy, expected_identities=expected)
    assert control.ok, control.to_dict()
    ahu1 = next(r for r in sql["FC1"] if r["equipment_id"] == "AHU-1")
    assert ahu1.get("active_hours") is not None
    mutated_999 = copy.deepcopy(sql)
    next(r for r in mutated_999["FC1"] if r["equipment_id"] == "AHU-1")["active_hours"] = 999.0
    v999 = compare(mutated_999, ref, policy, expected_identities=expected)
    assert not v999.ok and v999.active_hours_mismatches
    for blank in (None, float("nan")):
        mutated = copy.deepcopy(sql)
        next(r for r in mutated["FC1"] if r["equipment_id"] == "AHU-1")["active_hours"] = blank
        v = compare(mutated, ref, policy, expected_identities=expected)
        assert not v.ok, blank
        assert v.active_hours_mismatches, blank
        assert any("AHU-1" in line and "active_hours" in line for line in v.active_hours_mismatches)


def test_codex_negative_covered_hours_fails_on_inject_fixture():
    """Impossible negative coverage on assessed FC1 is a serialized denominator failure."""
    sql, ref, policy, expected = _inject_fc1_duckdb()
    mutated = copy.deepcopy(sql)
    next(r for r in mutated["FC1"] if r["equipment_id"] == "AHU-1")["covered_hours"] = -100.0
    v = compare(mutated, ref, policy, expected_identities=expected)
    assert not v.ok
    assert any("AHU-1" in line and "covered_hours" in line and "negative" in line
               for line in v.active_hours_mismatches)


def test_codex_ahu2_covered_hours_must_cover_subsets_on_inject_fixture():
    """output_gated_cov: fault_hours and active_hours are subsets of covered_hours. None/0/1/omitted fail."""
    sql, ref, policy, expected = _inject_fc1_duckdb()
    control = compare(sql, ref, policy, expected_identities=expected)
    assert control.ok, control.to_dict()
    ahu2 = next(r for r in sql["FC1"] if r["equipment_id"] == "AHU-2")
    assert float(ahu2["fault_hours"]) > 1
    assert float(ahu2["active_hours"]) > 1
    assert float(ahu2["covered_hours"]) > float(ahu2["active_hours"])
    for blank in (None, 0, 1):
        mutated = copy.deepcopy(sql)
        next(r for r in mutated["FC1"] if r["equipment_id"] == "AHU-2")["covered_hours"] = blank
        v = compare(mutated, ref, policy, expected_identities=expected)
        assert not v.ok, blank
        assert v.active_hours_mismatches, blank
        assert any("AHU-2" in line and "covered_hours" in line for line in v.active_hours_mismatches), (
            blank, v.active_hours_mismatches)
    omitted = copy.deepcopy(sql)
    del next(r for r in omitted["FC1"] if r["equipment_id"] == "AHU-2")["covered_hours"]
    v_omit = compare(omitted, ref, policy, expected_identities=expected)
    assert not v_omit.ok
    assert any("AHU-2" in line and "covered_hours" in line for line in structural_failures(v_omit)), (
        v_omit.to_dict())


def test_codex_ghost_unconfirmed_timeline_fails():
    """False lane for an invented subject against a declared zero-hour total must fail."""
    lane = [{"equipment_id": "ghost", "ts_ms": 100, "confirmed": False, "held_seconds": 300}]
    summary = [{"equipment_id": "A", "fault_hours": 0}]
    bad = timeline_parity_failures("FC1", lane, summary)
    assert bad, bad
    assert any("invented timeline subject" in line for line in bad)
    assert any("missing timeline subject" in line for line in bad)
    v = compare({"FC1": summary}, {"FC1": {"A": {"pandas": 0.0, "status": "PASS"}}},
                Policy(), timelines={"FC1": lane})
    assert not v.ok
    assert v.invented_rows and v.missing_rows
    assert v.row_set_mismatches


def test_timeline_blank_timestamp_and_replaced_subject_fail():
    summary = [{"equipment_id": "A", "fault_hours": 0}]
    blank = [{"equipment_id": "A", "ts_ms": "", "confirmed": False, "held_seconds": 300}]
    assert any("missing timestamp" in line for line in timeline_parity_failures("FC1", blank, summary))
    replaced = [{"equipment_id": "B", "ts_ms": 100, "confirmed": False, "held_seconds": 300}]
    bad = timeline_parity_failures("FC1", replaced, summary)
    assert any("invented" in line for line in bad)
    assert any("missing timeline subject" in line for line in bad)
    missing = timeline_parity_failures("FC1", [], summary)
    assert any("missing timeline subject" in line for line in missing)
    v = compare({"FC1": summary}, {"FC1": {"A": {"pandas": 0.0, "status": "PASS"}}},
                Policy(), timelines={"FC1": blank})
    assert not v.ok and v.missing_rows


def test_unassessed_metric_may_omit_sql_row():
    """AVG-ZONE-TEMP may omit all-null equipment (NOT_ASSESSED_*). FC1 skip still needs the NULL-hours row."""
    sql = {"AVG-ZONE-TEMP": [
        {"equipment_id": "E2", "avg_zone_temp": 21.0, "min_zone_temp": 21.0, "max_zone_temp": 21.0},
    ]}
    ref = {"AVG-ZONE-TEMP": {
        "E1": {"pandas": None, "status": "NOT_ASSESSED_ALL_NULL"},
        "E2": {"pandas": 21.0, "status": "PASS"},
    }}
    v = compare(sql, ref, Policy())
    assert v.ok, v.to_dict()
    assert not any("E1" in line for line in v.missing_rows)
    skip = {"FC1": [{"equipment_id": "AHU-1", "fault_hours": 1.0}]}
    skip_ref = {"FC1": {
        "AHU-1": {"pandas": 1.0, "status": "FAULT"},
        "AHU-4": {"pandas": None, "status": "SKIPPED_NO_RUN_PROOF"},
    }}
    v_fc1 = compare(skip, skip_ref, Policy())
    assert not v_fc1.ok
    assert any("AHU-4" in line for line in v_fc1.missing_rows)


def test_sensor_rule_does_not_require_equipment_row_without_bindings():
    """SV-RANGE skip equipment with no assessable sensor is not a missing SQL row."""
    assert catalog_requires_physical_row("FC1") and not catalog_requires_physical_row("SV-RANGE")
    sql = {"SV-RANGE": [SAT_A]}
    ref = {"SV-RANGE": {
        "AHU-1": {"pandas": 1.0, "status": "FAULT",
                  "pandas_sensor_fault_hours": {"discharge_air_temperature": 1.0}},
        "AHU-2": {"pandas": None, "status": "SKIPPED_MISSING_ROLES"},
    }}
    expected = {"SV-RANGE": expected_identities_from_bindings(
        [{"equipment_id": "AHU-1", "series_id": "sat-a", "sensor_role": "discharge_air_temperature"}], "SV-RANGE")}
    v = compare(sql, ref, Policy(), expected_identities=expected)
    assert v.ok, v.to_dict()
    assert not v.missing_rows


def test_timeline_parity_failures_materializes_iterators():
    lane = iter([{"equipment_id": "A", "ts_ms": 1, "confirmed": True, "held_seconds": 3600}])
    summary = iter([{"equipment_id": "A", "fault_hours": 1.0}])
    assert timeline_parity_failures("FC1", lane, summary) == []


def test_timeline_nonfinite_held_seconds_on_confirmed_fails():
    summary = [{"equipment_id": "A", "fault_hours": 1.0}]
    for bad_held in (float("nan"), float("inf")):
        lane = [{"equipment_id": "A", "ts_ms": 1, "confirmed": True, "held_seconds": bad_held}]
        bad = timeline_parity_failures("FC1", lane, summary)
        assert any("held_seconds" in line for line in bad), (bad_held, bad)
        v = compare({"FC1": summary}, {"FC1": {"A": {"pandas": 1.0, "status": "PASS"}}},
                    Policy(), timelines={"FC1": lane})
        assert not v.ok, bad_held


def test_compare_extra_timeline_rule_uses_empty_summary_population():
    ghost = [{"equipment_id": "ghost", "ts_ms": 100, "confirmed": False, "held_seconds": 300}]
    v = compare(MATCHING, REF, Policy(), timelines={"NOPE": ghost})
    assert not v.ok
    assert v.invented_rows
    assert any("invented timeline subject" in line for line in v.invented_rows)


def test_fc1_unconfirmed_duplicate_timestamp_ignores_junk_series_id():
    lane = [
        {"equipment_id": "AHU-1", "series_id": "a", "ts_ms": 1, "confirmed": False, "held_seconds": 300},
        {"equipment_id": "AHU-1", "series_id": "b", "ts_ms": 1, "confirmed": False, "held_seconds": 300},
    ]
    summary = [{"equipment_id": "AHU-1", "fault_hours": 0}]
    bad = timeline_parity_failures("FC1", lane, summary)
    assert any("duplicate" in line for line in bad), bad


def test_dropped_series_hours_match_but_row_set_fails():
    """Role maximum can still match pandas hours; notebook MATCH must not follow that."""
    v = compare({"SV-RANGE": [SAT_A]}, SAT_REF, Policy(), expected_identities=SAT_EXPECTED)
    assert not v.ok and v.missing_rows
    assert "SV-RANGE" not in v.diverged
    assert "SV-RANGE" in v.per_rule  # hours agree; identity does not


def test_datafusion_fault_hours_agree_rejects_omitted_equipment():
    import importlib.util

    path = ROOT / "open_fdd" / "notebook" / "datafusion.py"
    spec = importlib.util.spec_from_file_location("ofdd_nb_datafusion", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sql = [{"equipment_id": "AHU-1", "fault_hours": 1.0},
           {"equipment_id": "AHU-4", "fault_hours": None}]
    df_rows = [{"equipment_id": "AHU-1", "fault_hours": 1.0}]
    ok, note = mod.fault_hours_agree(sql, df_rows)
    assert ok is False and note and "AHU-4" in note


def test_harness_compare_only_filters_unexpected_sql_rules():
    from open_fdd.parity import generate
    from harness import compare as harness_compare

    ds = generate(0, 2, 1, "basic")
    sql_fc1 = [{"equipment_id": "AHU-1", "fault_hours": 0.0},
               {"equipment_id": "AHU-2", "fault_hours": 0.0}]
    data = {"dataset": ds, "results": {"duckdb-py": {
        "FC1": sql_fc1,
        "NOPE": [{"equipment_id": "AHU-1", "fault_hours": 0.0}],
    }}}
    unfiltered = compare({"FC1": sql_fc1, "NOPE": data["results"]["duckdb-py"]["NOPE"]},
                         {"FC1": {"AHU-1": {"pandas": 0.0, "status": "PASS"},
                                  "AHU-2": {"pandas": 0.0, "status": "PASS"}}}, Policy())
    assert not unfiltered.ok and unfiltered.invented_rows
    rep = harness_compare(data, only={"FC1"})
    assert "NOPE" not in (rep["verdict"].invented_rows or [])
    # hours on 2x1 basic FC1 may be nonzero; only the extra-rule identity leak is in scope
    assert all("unexpected rule id" not in line for line in rep["verdict"].invented_rows)
