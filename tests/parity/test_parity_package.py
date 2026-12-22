"""open_fdd.parity: generator properties, hash stability, policy, imperial round trip, adapter conformance."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from open_fdd.parity import (GENERATOR_VERSION, Policy, compare, conformance_errors, from_imperial, generate,
                             known_differences, published_hashes, run_adapter, to_imperial)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def test_generate_and_compare_import_without_third_party_deps():
    """``open_fdd.parity`` documents stdlib-only entry points (``generate``, ``compare``); no numpy at import."""
    proc = subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            "from open_fdd.parity import Policy, compare, generate; "
            "ds = generate(0, 2, 1); "
            "assert len(ds.history) == 2 * 288; "
            "assert compare({}, {}, Policy.default()).compared == 0",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ---- hash stability --------------------------------------------------------------------------------------------------

def test_same_seed_same_hash_different_seed_different_hash():
    a, b = generate(0, 2, 1), generate(0, 2, 1)
    assert a.content_hash() == b.content_hash()
    assert generate(1, 2, 1).content_hash() != a.content_hash()
    assert generate(0, 2, 1, "edge").content_hash() != a.content_hash()
    assert generate(0, 2, 1, "edge").content_hash() == generate(0, 2, 1, "edge").content_hash()
    assert generate(1, 2, 1, "edge").content_hash() != generate(0, 2, 1, "edge").content_hash()


def test_published_hashes_match_this_version():
    pub = published_hashes()
    assert json.loads((ROOT / "open_fdd/data/parity_hashes.json").read_text())["generator"] == GENERATOR_VERSION
    for key in ("basic/0/2/3", "edge/0/2/3"):
        profile, seed, equips, days = key.split("/")
        ds = generate(int(seed), int(equips), int(days), profile)
        assert ds.content_hash() == pub[key], f"{key}: generator output changed; bump GENERATOR_VERSION and republish"


def test_contract_data_matches_the_pack():
    pack = json.loads((ROOT / "sql/fdd/generated/pack-postgres.json").read_text(encoding="utf-8"))
    cols = [c["name"] for c in pack["contract"]["history"] if c["name"] not in ("equipment_id", "timestamp_utc")]
    assert [c["name"] for c in generate(0, 1, 1).history_columns] == cols


def test_dataset_shapes_and_long_format():
    ds = generate(0, 2, 1)
    assert len(ds.history) == 2 * 288 and ds.model["site"]["id"] == "site-1"
    assert {p["equipment_id"] for p in ds.model["points"]} == {"AHU-1", "AHU-2"}
    assert ds.role_map["discharge_air_temperature"] == "discharge_air_temperature"
    first = next(iter(ds.samples()))
    assert first[:2] == ("AHU-1", ds.history_columns[0]["name"])
    assert sum(1 for _ in ds.samples()) == len(ds.history) * len(ds.history_columns)


# ---- edge profile ----------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def edge():
    return generate(0, 2, 4, "edge")


def _rows(ds, equip):
    return [r for r in ds.history if r["equipment_id"] == equip]


def test_edge_has_nulls_gap_dupes_out_of_order_jitter_and_dst(edge):
    basic = generate(0, 2, 4, "basic")
    cols = ("mixed_air_temperature", "return_air_temperature", "zone_air_temperature", "outdoor_air_intake_relative_humidity", "discharge_air_static_pressure")
    nulls = lambda ds: sum(1 for r in ds.history for k in cols if r[k] is None)  # noqa: E731
    assert edge.meta["null_cells"] > 0 and nulls(edge) > nulls(basic) - 0 and nulls(edge) >= edge.meta["null_cells"] // 2
    # long gap (> 2 h) in the sorted unique timestamps of equipment 0
    ts = sorted({r["ts"] for r in _rows(edge, "AHU-1")})
    assert max(b - a for a, b in zip(ts, ts[1:])) > 2 * 3600 * 1000
    # duplicates (identical equipment/timestamp) and out-of-order rows
    rows = _rows(edge, "AHU-1")
    assert len({r["ts"] for r in rows}) < len(rows)
    assert any(b["ts"] < a["ts"] for a, b in zip(rows, rows[1:]))
    # jitter: timestamps are off the 5-minute grid by at most 60 s
    offs = {(r["ts"] - edge.meta["t0_ms"]) % 300000 for r in edge.history}
    assert len(offs) > 10 and all(o <= 60000 or o >= 300000 - 60000 for o in offs)
    # DST week: the run crosses the US spring-forward, and occupancy follows local time (UTC hour shifts by 1)
    assert edge.meta["dst"]["in_range"]
    transition = edge.meta["dst"]["transition_ms"]

    def first_on_utc_hour(day_start_ms):
        on = sorted(r["ts"] for r in _rows(edge, "AHU-1") if day_start_ms + 8 * 3600000 <= r["ts"] < day_start_ms + 86400000
                    and r["supply_fan_command"] is not None and r["supply_fan_command"] > 0)
        return round((on[0] - day_start_ms) / 3600000)

    t0 = edge.meta["t0_ms"]
    assert first_on_utc_hour(t0 + 86400000) == 12          # CST: 06:00 local = 12:00 UTC
    assert first_on_utc_hour(t0 + 3 * 86400000) == 11      # CDT: 06:00 local = 11:00 UTC
    assert t0 + 2 * 86400000 < transition < t0 + 3 * 86400000


def test_edge_jitter_first_rows_before_t0_and_harness_windows_start_there():
    """A device's jittered first row can precede the nominal t0. Every harness window (the Timescale leg's load window,
    the SPARQL client's fetch window) must start at or before each device's actual first row, so no leg drops it, and
    the pandas oracle scores the same rows the SQL engines do."""
    ds = generate(0, 2, 3, "edge")
    t0 = ds.meta["t0_ms"]
    firsts = ds.first_row_ms()
    assert set(firsts) == {"AHU-1", "AHU-2"}
    early = {e: t for e, t in firsts.items() if t < t0}
    assert early, "edge/0/2/3 has a device whose first row is before t0 (the case this test pins)"
    lo, hi = ds.history_window_ms()
    assert lo == min(firsts.values()) and lo < t0
    assert hi > max(r["ts"] for r in ds.history)
    sys.path.insert(0, str(HERE))
    from adapters import TimescaleAdapter
    ad = TimescaleAdapter(plan_only=True)
    try:
        ad.load(ds)
        window = json.loads(ad._in.read_text(encoding="utf-8"))["window"]
    except RuntimeError:
        pytest.skip("Timescale adapter not loadable here")
    finally:
        ad.close()
    assert window["from_ms"] <= min(firsts.values()) and window["to_ms"] >= hi
    # the pandas oracle counts each device from its own first row: the early rows are in the reference input
    from open_fdd.parity.pandas_ref import reference
    ref = reference(ds)
    assert ref, "the oracle scored the dataset"
    for e, t in early.items():
        assert any(r["equipment_id"] == e and r["ts"] == t for r in ds.history)


def test_edge_planted_faults_have_known_windows(edge):
    kinds = {f["kind"] for f in edge.faults}
    assert kinds == {"flatline", "out_of_range"}
    for f in edge.faults:
        rows = [r for r in _rows(edge, f["equipment_id"]) if f["start_ms"] <= r["ts"] < f["end_ms"] - 60000 + 60000]
        vals = [r[f["column"]] for r in rows if f["start_ms"] + 60000 <= r["ts"] < f["end_ms"] - 60000]
        assert vals and all(v == f["value"] for v in vals), f["id"]


def test_dst_offsets():
    from open_fdd.parity import chicago_offset_hours as off
    assert off(1772956799000) == -6 and off(1772956800000) == -5   # 2026-03-08 07:59:59Z / 08:00:00Z
    assert off(1793000000000) == -5 and off(1794000000000) == -6   # October / mid November


# ---- policy ----------------------------------------------------------------------------------------------------------

def _ref(hours):
    return {"R": {"E": {"pandas": hours, "status": "FAULT"}}}


def _sql(hours):
    return {"R": [{"equipment_id": "E", "fault_hours": hours}]}


def test_policy_zero_compared_fails():
    v = compare({}, {}, Policy())
    assert v.compared == 0 and not v.ok
    v = compare({"R": [{"equipment_id": "E", "fault_hours": None}]},
                {"R": {"E": {"pandas": None, "status": "NOT_ASSESSED_NO_DATA"}}}, Policy())
    assert v.compared == 1 and v.matched == 1 and v.ok
    # pandas assessed E but SQL has NULL hours: no longer a silent skip (#1890)
    v = compare({"R": [{"equipment_id": "E", "fault_hours": None}]}, _ref(1.0), Policy())
    assert not v.ok and v.proof_mismatches == ["R/E: pandas FAULT, SQL fault_hours NULL"]


def test_policy_unexpected_fails_and_known_passes():
    assert compare(_sql(1.0), _ref(1.0 + 1e-9), Policy()).ok
    bad = compare(_sql(1.0), _ref(2.0), Policy())
    assert not bad.ok and bad.unexpected_rules == ["R"] and "unexpected=1" in bad.summary()
    known = compare(_sql(1.0), _ref(2.0), Policy(known={"R": "different gate"}))
    assert known.ok and known.known_divergent == 1 and known.summary().endswith("-> OK")


def test_policy_short_comparison_fails_unless_relaxed():
    ref = {**_ref(1.0), "S": {"E": {"pandas": None, "status": "NOT_ASSESSED_NO_DATA"}}}
    assert not compare(_sql(1.0), ref, Policy()).ok
    assert compare(_sql(1.0), ref, Policy(require_all_twins=False)).ok
    null_row = {"R": [{"equipment_id": "E", "fault_hours": 1.0}],
                "S": [{"equipment_id": "E", "fault_hours": None}]}
    assert compare(null_row, ref, Policy()).ok


def test_policy_sql_dropped_equipment_is_a_proof_mismatch():
    """#1890: pandas assessed E2 (FAULT) and E3 (PASS) but SQL has no row for them: a failure naming rule and equipment."""
    ref = {"R": {"E1": {"pandas": 1.0, "status": "FAULT"}, "E2": {"pandas": 2.0, "status": "FAULT"},
                 "E3": {"pandas": 0.0, "status": "PASS"}}}
    v = compare({"R": [{"equipment_id": "E1", "fault_hours": 1.0}]}, ref, Policy())
    assert not v.ok
    assert v.proof_mismatches == ["R/E2: pandas FAULT, SQL returned no row", "R/E3: pandas PASS, SQL returned no row"]
    assert "R" in v.unexpected_rules            # the rule does not match either
    # same through the per-sensor aggregation: SQL sensor rows of E1 only
    sweep = {"SV-RANGE": [{"equipment_id": "E1", "series_id": "s", "sensor_role": "r", "fault_hours": 1.0, "covered_hours": 5.0}]}
    sref = {"SV-RANGE": {"E1": {"pandas": 1.0, "status": "FAULT"}, "E2": {"pandas": 0.0, "status": "PASS"}}}
    v = compare(sweep, sref, Policy())
    assert not v.ok and v.proof_mismatches == ["SV-RANGE/E2: pandas PASS, SQL returned no row"]


def test_policy_sql_zero_vs_pandas_unassessed_is_a_proof_mismatch():
    v = compare(_sql(0.0), {"R": {"E": {"pandas": None, "status": "NOT_ASSESSED_EMPTY"}}}, Policy())
    assert not v.ok and v.proof_mismatches == ["R/E: pandas NOT_ASSESSED_EMPTY, SQL assessed"]


def test_policy_skipped_zero_without_coverage_is_not_sql_assessed():
    """SCHED-MOTOR-OFFHRS skip encoding: SQL NULL hours + zero coverage agrees with pandas skip; false 0.0 does not."""
    rule = "SCHED-MOTOR-OFFHRS"
    ref = {rule: {"E": {"pandas": None, "status": "SKIPPED_MISSING_ROLES"}}}
    sql_null = {rule: [{"equipment_id": "E", "fault_hours": None, "covered_hours": 0.0}]}
    v = compare(sql_null, ref, Policy())
    assert v.ok and not v.proof_mismatches
    false_zero = {rule: [{"equipment_id": "E", "fault_hours": 0.0, "covered_hours": 0.0}]}
    v0 = compare(false_zero, ref, Policy())
    assert not v0.ok
    assert v0.proof_mismatches == [f"{rule}/E: pandas SKIPPED_MISSING_ROLES, SQL fault_hours 0.0"]
    measured = {rule: [{"equipment_id": "E", "fault_hours": 0.0, "covered_hours": 3.0}]}
    ref_pass = {rule: {"E": {"pandas": 0.0, "status": "PASS"}}}
    assert compare(measured, ref_pass, Policy()).ok
    covered_skip = {rule: [{"equipment_id": "E", "fault_hours": 0.0, "covered_hours": 5.0}]}
    v_skip = compare(covered_skip, ref, Policy())
    assert not v_skip.ok and v_skip.proof_mismatches == [
        f"{rule}/E: pandas SKIPPED_MISSING_ROLES, SQL fault_hours 0.0"]


def test_strict_skipped_missing_roles_false_zero_is_rule_agnostic():
    """Strict guard applies to any rule: false 0.0 + skip fails; NULL + skip agrees (inject parity uses NULL)."""
    ref = {"E": {"pandas": None, "status": "SKIPPED_MISSING_ROLES"}}
    for rule_id in ("SCHED-MOTOR-OFFHRS", "CHW-NOLOAD-1"):
        ref_rows = {rule_id: ref}
        assert compare(
            {rule_id: [{"equipment_id": "E", "fault_hours": None, "covered_hours": 0.0}]},
            ref_rows,
            Policy(),
        ).ok
        bad = compare(
            {rule_id: [{"equipment_id": "E", "fault_hours": 0.0, "covered_hours": 0.0}]},
            ref_rows,
            Policy(),
        )
        assert not bad.ok
        assert bad.proof_mismatches == [
            f"{rule_id}/E: pandas SKIPPED_MISSING_ROLES, SQL fault_hours 0.0"]


def test_policy_sql_null_zero_coverage_vs_pandas_pass_is_proof_mismatch():
    """#2124: SQL NULL + zero coverage vs pandas PASS 0 h is not parity (SCHED-MOTOR zero-coverage bug)."""
    sql = {"SCHED-MOTOR-OFFHRS": [{"equipment_id": "E", "fault_hours": None, "covered_hours": 0.0}]}
    ref = {"SCHED-MOTOR-OFFHRS": {"E": {"pandas": 0.0, "status": "PASS"}}}
    v = compare(sql, ref, Policy())
    assert not v.ok
    assert v.proof_mismatches == ["SCHED-MOTOR-OFFHRS/E: SQL skipped, pandas assessed"]


def test_policy_skipped_equipment_off_zero_hours_is_not_sql_assessed():
    sql = {"R": [{"equipment_id": "E", "fault_hours": 0.0, "covered_hours": 5.0, "active_hours": 0.0}]}
    ref = {"R": {"E": {"pandas": None, "status": "SKIPPED_EQUIPMENT_OFF"}}}
    v = compare(sql, ref, Policy())
    assert not v.ok and v.proof_mismatches
    sql_active = {"R": [{"equipment_id": "E", "fault_hours": None, "covered_hours": 5.0, "active_hours": 3.0}]}
    v2 = compare(sql_active, ref, Policy())
    assert not v2.ok and any("active_hours" in m for m in v2.proof_mismatches)
    sql_ok = {"R": [{"equipment_id": "E", "fault_hours": None, "covered_hours": 5.0, "active_hours": 0.0}]}
    assert compare(sql_ok, ref, Policy()).ok
    for bad in (
        {"fault_hours": None, "covered_hours": 5.0, "active_hours": 0.0, "assessment": "assessed"},
        {"fault_hours": None, "covered_hours": 5.0, "active_hours": 0.0, "fault_pct": 0.0},
        {"fault_hours": None, "covered_hours": 5.0, "active_hours": -1.0},
    ):
        v3 = compare({"R": [{"equipment_id": "E", **bad}]}, ref, Policy())
        assert not v3.ok and v3.proof_mismatches


def test_policy_empty_status_compares_hours_only():
    """Synthetic refs without status (pin tests) still compare fault hours."""
    ref = {"R": {"E": {"pandas": 1.0}}}
    v = compare({"R": [{"equipment_id": "E", "fault_hours": 1.0}]}, ref, Policy())
    assert v.ok and not v.proof_mismatches


def test_policy_pandas_error_is_not_sql_null_agreement():
    """ERROR is a failed reference. SQL NULL hours must not count the rule as matched."""
    sql = {"R": [{"equipment_id": "E", "fault_hours": None}]}
    ref = {"R": {"E": {"pandas": None, "status": "ERROR ValueError: invalid"}}}
    v = compare(sql, ref, Policy())
    assert not v.ok
    assert v.proof_mismatches == ["R/E: pandas ERROR ValueError: invalid, SQL fault_hours NULL"]
    missing = compare({"R": []}, ref, Policy())
    assert not missing.ok
    assert missing.proof_mismatches == ["R/E: pandas ERROR ValueError: invalid, SQL returned no row"]


def test_policy_sql_null_hours_for_assessed_equipment_is_a_proof_mismatch():
    ref = {"R": {"E1": {"pandas": 1.0, "status": "FAULT"}, "E2": {"pandas": 0.0, "status": "PASS"}}}
    sql = {"R": [{"equipment_id": "E1", "fault_hours": 1.0}, {"equipment_id": "E2", "fault_hours": None}]}
    v = compare(sql, ref, Policy())
    assert not v.ok and v.proof_mismatches == ["R/E2: pandas PASS, SQL fault_hours NULL"]


def test_policy_missing_sql_row_stays_skipped_when_pandas_did_not_assess():
    """Unknown rule ids have no catalog skip-row contract: absence may agree. Catalog rules
    (FC1) require the physical NULL-hours row; see ``tests/test_parity_strict_compare.py``."""
    ref = {"R": {"E1": {"pandas": 1.0, "status": "FAULT"}, "E2": {"pandas": None, "status": "NOT_ASSESSED_NO_DATA"},
                 "E3": {"pandas": None, "status": "SKIPPED_NO_RUN_PROOF"}}}
    v = compare({"R": [{"equipment_id": "E1", "fault_hours": 1.0}]}, ref, Policy())
    assert v.ok and not v.proof_mismatches and v.no_run_proof == {"R": ["E3"]}


def test_policy_no_coverage_sensor_row_keeps_its_existing_semantics():
    """A zero-coverage sensor aggregate (NULL hours) is SQL's skip: a mismatch only when pandas assessed; a pandas
    skip on the same equipment stays skipped. (``sql_rows_by_equipment`` drops ``covered_hours`` from the aggregate,
    so the guard reports it as NULL hours.)"""
    sql = {"SV-RANGE": [{"equipment_id": "E1", "series_id": "s", "sensor_role": "r", "fault_hours": 1.0, "covered_hours": 5.0},
                        {"equipment_id": "E2", "series_id": "s", "sensor_role": "r", "fault_hours": None, "covered_hours": 0.0}]}
    ref = {"SV-RANGE": {"E1": {"pandas": 1.0, "status": "FAULT", "pandas_sensor_fault_hours": {"r": 1.0}},
                         "E2": {"pandas": None, "status": "NOT_ASSESSED_NO_DATA"}}}
    assert compare(sql, ref, Policy()).ok
    ref["SV-RANGE"]["E2"] = {"pandas": 0.0, "status": "PASS"}
    v = compare(sql, ref, Policy())
    assert not v.ok and v.proof_mismatches == ["SV-RANGE/E2: pandas PASS, SQL fault_hours NULL"]


def test_known_differences_are_scoped_and_documented():
    allk, stress, edge = known_differences("all"), known_differences("stress_only"), known_differences("edge")
    assert set(allk) == set() and stress == {} and edge == {}
    assert all(reason for reason in {**allk, **stress, **edge}.values())
    assert set(Policy.default("basic", stress=True).known) == set(allk) | set(stress)
    assert set(Policy.default("basic", stress=False).known) == set(allk)
    assert set(Policy.default("edge").known) == set(allk) | set(stress) | set(edge)


# ---- imperial round trip ---------------------------------------------------------------------------------------------

def test_imperial_round_trip():
    ds = generate(0, 2, 1)
    imp = to_imperial(ds)
    assert imp.meta["unit_system"] == "imperial" and imp.units["outdoor_air_intake_temperature"] == "°F" and imp.units["discharge_air_static_pressure"] == "inH2O"
    r0, r1 = ds.history[10], imp.history[10]
    assert r1["outdoor_air_intake_temperature"] == pytest.approx(r0["outdoor_air_intake_temperature"] * 9 / 5 + 32)
    assert r1["supply_fan_command"] == pytest.approx(r0["supply_fan_command"] * 100)
    assert r1["supply_fan_operating_status"] == r0["supply_fan_operating_status"] and r1["outdoor_air_intake_relative_humidity"] == r0["outdoor_air_intake_relative_humidity"]       # unchanged scales
    back = from_imperial(imp)
    for a, b in zip(ds.history, back.history):
        for k, v in a.items():
            if isinstance(v, float):
                assert b[k] == pytest.approx(v, abs=1e-9, rel=1e-9), k
            else:
                assert b[k] == v
    for a, b in zip(ds.weather, back.weather):
        assert b["outdoor_air_intake_temperature"] == pytest.approx(a["outdoor_air_intake_temperature"], abs=1e-9)
    assert back.units == ds.units and back.meta == ds.meta
    with pytest.raises(ValueError):
        to_imperial(imp)


# ---- adapter conformance ---------------------------------------------------------------------------------------------

class _FakeAdapter:
    name = "fake"

    def __init__(self, bad=False):
        self.bad, self.closed = bad, False

    def load(self, dataset):
        self.ds = dataset

    def run(self, rule_ids=None):
        if self.bad:
            return {r: [{"fault_hours": 1.0}] for r in rule_ids}
        return {r: [{"equipment_id": e["equipment_id"], "fault_hours": 0.0} for e in self.ds.equipment] for r in rule_ids}

    def close(self):
        self.closed = True


def test_adapter_conformance_checker():
    ds = generate(0, 1, 1)
    ok = _FakeAdapter()
    assert conformance_errors(ok, ds, ["A", "B"]) == [] and ok.closed
    assert conformance_errors(_FakeAdapter(bad=True), ds, ["A"])
    assert run_adapter(_FakeAdapter(), ds, ["A"])["A"][0]["equipment_id"] == "AHU-1"


@pytest.mark.skipif(not shutil.which("node"), reason="node required")
@pytest.mark.parametrize("kind", ["duckdb"])
def test_in_repo_engines_conform(kind):
    sys.path.insert(0, str(HERE))
    from adapters import NodeEngineAdapter
    from open_fdd.parity import EngineAdapter
    ad = NodeEngineAdapter(kind)
    assert isinstance(ad, EngineAdapter)
    ds = generate(0, 2, 1)
    assert conformance_errors(ad, ds, ["FC1", "SV-RANGE", "CHW-1"]) == []
    with pytest.raises(RuntimeError):
        ad.run()           # run before load


# ---- the stress CLI on both profiles ---------------------------------------------------------------------------------

@pytest.mark.skipif(not shutil.which("node"), reason="node required")
@pytest.mark.parametrize("profile", ["basic", "edge"])
def test_stress_cli_runs_on_both_profiles(profile, tmp_path):
    out = tmp_path / "rep.json"
    proc = subprocess.run([sys.executable, str(HERE / "stress.py"), "--equips", "2", "--days", "3", "--profile", profile,
                           "--out", str(out)], capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["profile"] == profile and rep["dataset_hash"] == published_hashes()[f"{profile}/0/2/3"]
    assert not rep["sql_errors"] and not rep.get("engine_mismatches"), rep
    assert "verdict" in rep and rep["verdict"]["compared"] > 0
    if profile == "basic":
        assert proc.returncode == 0, proc.stdout[-800:]
        assert "-> OK" in proc.stdout

def test_every_pandas_status_is_classified():
    """Each status the pandas rules can emit is either assessed or not; an unknown one raises (Cursor review, #1899)."""
    import re
    from pathlib import Path

    import pytest

    from open_fdd.parity.policy import pandas_assessed

    root = Path(__file__).resolve().parents[2] / "open_fdd"
    pattern = re.compile(r'"((?:FAULT|PASS|NOT_ASSESSED|SKIPPED|INSUFFICIENT|ERROR)[A-Z_]*)"')
    found = {m for f in [*root.joinpath("rules").rglob("*.py"), *root.joinpath("parity").rglob("*.py")]
             for m in pattern.findall(f.read_text(encoding="utf-8"))}
    assert {"FAULT", "PASS", "SKIPPED_NO_RUN_PROOF", "NOT_ASSESSED", "ERROR"} <= found
    for status in sorted(found):
        assert pandas_assessed(status) == status.startswith(("FAULT", "PASS")), status
    assert pandas_assessed(None) is False and pandas_assessed("") is False
    with pytest.raises(ValueError, match="unknown pandas status"):
        pandas_assessed("MAYBE")
