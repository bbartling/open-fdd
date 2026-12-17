"""Three-engine gate helpers and negative cases (#1835)."""
from __future__ import annotations

from open_fdd.parity.pandas_ref import twin_rule_ids
from open_fdd.parity.three_engine_coverage import FAULT_RULE_COUNT, analytics_query_names, coverage_from_inventory
from open_fdd.parity.three_engine_gate import coverage_from_stress_report, missing_rule_ids, validate_stress_report


def _passing_stress_report() -> dict:
    twins, _ = twin_rule_ids()
    names = analytics_query_names()
    status = {rid: "matched" for rid in twins}
    status["SV-RATE"] = "known_divergent"
    return {
        "engines": ["duckdb-py", "datafusion"],
        "rules_executed_by_engine": {"duckdb-py": 92, "datafusion": 92},
        "rules_compared": len(twins),
        "missing_rules_by_engine": {"duckdb-py": [], "datafusion": []},
        "sql_cross_engine_mismatches": {"duckdb-py_vs_datafusion": []},
        "verdict": {
            "compared": len(twins),
            "matched": len(twins) - 1,
            "known_divergent": 1,
            "unexpected": 0,
            "unexpected_rules": [],
            "ok": True,
        },
        "pandas_compared_rule_ids": list(twins),
        "pandas_per_rule_status": status,
        "analytics": {
            "engines": ["duckdb", "datafusion"],
            "counts": {"match": 22},
            "queries": {
                n: {
                    "verdict": "match",
                    "engines": {"duckdb": {"verdict": "match"}, "datafusion": {"verdict": "match"}},
                }
                for n in names
            },
        },
    }


def test_missing_rule_ids_detects_absent_catalog_entries():
    assert missing_rule_ids({"SV-RANGE": []}, ["SV-RANGE", "SV-RATE"]) == ["SV-RATE"]


def test_coverage_from_stress_report_uses_measured_fields():
    rep = _passing_stress_report()
    c = coverage_from_stress_report(rep)
    assert c.rules_executed == FAULT_RULE_COUNT
    assert c.rules_compared_pandas == len(twin_rule_ids()[0])
    assert c.rules_matched_pandas == len(twin_rule_ids()[0]) - 1
    assert c.rules_sql_cross_matched == FAULT_RULE_COUNT
    assert c.analytics_parity == 22


def test_coverage_from_inventory_requires_explicit_parity_counts():
    c = coverage_from_inventory(
        rules_executed=92,
        rules_parity_compared=86,
        analytics_executed=22,
        analytics_parity=22,
    )
    assert c.rules_parity == 86
    assert "executed 92/92" in c.rules_line()
    assert "86" in c.rules_line() or c.rules_parity == 86


def test_validate_passing_stress_report_from_disk_profile():
    assert not validate_stress_report(_passing_stress_report())


def test_stress_check_rejects_hollow_verdict_summary():
    shell = _passing_stress_report()
    assert validate_stress_report({**shell, "verdict": {}}, label="empty-verdict.json")
    bogus = {
        **shell,
        "verdict": {**shell["verdict"], "ok": False},
        "pandas_compared_rule_ids": ["FAKE-RULE"],
        "pandas_per_rule_status": {"FAKE-RULE": "matched"},
    }
    errs = validate_stress_report(bogus, label="bogus-verdict.json")
    assert errs
    assert any("invalid for twin" in e or "ok is not true" in e for e in errs)


def test_validate_rejects_fake_compared_rule_id():
    rep = _passing_stress_report()
    ids = list(rep["pandas_compared_rule_ids"])
    ids[0] = "NOT-A-REAL-RULE"
    rep["pandas_compared_rule_ids"] = ids
    rep["pandas_per_rule_status"] = {rid: rep["pandas_per_rule_status"].get(rid, "matched") for rid in ids}
    rep["pandas_per_rule_status"]["NOT-A-REAL-RULE"] = "matched"
    assert any("invalid for twin" in e for e in validate_stress_report(rep))


def test_validate_rejects_per_rule_status_diverged_mismatch():
    rep = _passing_stress_report()
    rid = rep["pandas_compared_rule_ids"][0]
    rep["pandas_per_rule_status"][rid] = "diverged"
    assert any("per-rule diverged" in e or "unexpected_rules" in e for e in validate_stress_report(rep))


def test_validate_rejects_analytics_engine_error_verdict():
    rep = _passing_stress_report()
    q = rep["analytics"]["queries"]["zone_comfort"]
    q["engines"]["datafusion"]["verdict"] = "error"
    assert any("zone_comfort" in e and "error" in e for e in validate_stress_report(rep))


def test_coverage_from_stress_report_without_engines_is_zero_rules():
    c = coverage_from_stress_report({"analytics": {"counts": {"match": 22}}})
    assert c.rules_executed == 0


def test_stress_check_rejects_analytics_only_report():
    names = analytics_query_names()
    rep = {
        "analytics": {
            "engines": ["duckdb", "datafusion"],
            "counts": {"match": 22},
            "queries": {n: {"verdict": "match"} for n in names},
        }
    }
    errs = validate_stress_report(rep, label="analytics-only.json")
    assert errs
    assert any("FDD engines" in e or "rules_executed" in e for e in errs)


def test_stress_gate_fails_on_sql_cross_engine_divergence():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from stress import engines_disagree  # noqa: E402

    ref = {"R1": [{"equipment_id": "e1", "fault_hours": 1.0}]}
    other = {"R1": [{"equipment_id": "e1", "fault_hours": 2.0}]}
    bad = engines_disagree({"duckdb-py": ref, "datafusion": other}, "datafusion", ref_engine="duckdb-py")
    assert bad
