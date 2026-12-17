"""Three-engine gate helpers and negative cases (#1835)."""
from __future__ import annotations

from open_fdd.parity.three_engine_coverage import FAULT_RULE_COUNT, coverage_from_inventory
from open_fdd.parity.three_engine_gate import coverage_from_stress_report, missing_rule_ids


def test_missing_rule_ids_detects_absent_catalog_entries():
    assert missing_rule_ids({"SV-RANGE": []}, ["SV-RANGE", "SV-RATE"]) == ["SV-RATE"]


def test_coverage_from_stress_report_uses_measured_fields():
    from open_fdd.parity.three_engine_coverage import analytics_query_names

    names = analytics_query_names()
    compared_ids = [f"R{i}" for i in range(86)]
    rep = {
        "engines": ["duckdb-py", "datafusion"],
        "rules_executed_by_engine": {"duckdb-py": 92, "datafusion": 92},
        "rules_compared": 86,
        "missing_rules_by_engine": {"duckdb-py": [], "datafusion": []},
        "sql_cross_engine_mismatches": {"duckdb-py_vs_datafusion": []},
        "verdict": {
            "compared": 86,
            "matched": 85,
            "known_divergent": 1,
            "unexpected": 0,
            "unexpected_rules": [],
            "ok": True,
        },
        "pandas_compared_rule_ids": compared_ids,
        "pandas_per_rule_status": {rid: "matched" for rid in compared_ids},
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
    c = coverage_from_stress_report(rep)
    assert c.rules_executed == FAULT_RULE_COUNT
    assert c.rules_compared_pandas == 86
    assert c.rules_matched_pandas == 85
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


def test_stress_check_rejects_hollow_verdict_summary():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "parity"))
    from three_engine_stress_check import validate_report  # noqa: E402

    from open_fdd.parity.three_engine_coverage import analytics_query_names

    names = analytics_query_names()
    shell = {
        "engines": ["duckdb-py", "datafusion"],
        "rules_executed_by_engine": {"duckdb-py": 92, "datafusion": 92},
        "rules_compared": 92,
        "missing_rules_by_engine": {"duckdb-py": [], "datafusion": []},
        "sql_cross_engine_mismatches": {"duckdb-py_vs_datafusion": []},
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
    empty = {**shell, "verdict": {}}
    assert validate_report(empty, label="empty-verdict.json")
    bogus = {
        **shell,
        "verdict": {
            "compared": 86,
            "matched": 85,
            "known_divergent": 1,
            "unexpected": 0,
            "unexpected_rules": [],
            "ok": False,
        },
        "pandas_compared_rule_ids": ["R1"],
        "pandas_per_rule_status": {"R1": "matched"},
    }
    errs = validate_report(bogus, label="bogus-verdict.json")
    assert errs
    assert any("ok is not true" in e or "pandas_compared_rule_ids length" in e for e in errs)


def test_coverage_from_stress_report_without_engines_is_zero_rules():
    c = coverage_from_stress_report({"analytics": {"counts": {"match": 22}}})
    assert c.rules_executed == 0


def test_stress_check_rejects_analytics_only_report():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "parity"))
    from three_engine_stress_check import validate_report  # noqa: E402

    from open_fdd.parity.three_engine_coverage import analytics_query_names

    names = analytics_query_names()
    rep = {
        "analytics": {
            "engines": ["duckdb", "datafusion"],
            "counts": {"match": 22},
            "queries": {n: {"verdict": "match"} for n in names},
        }
    }
    errs = validate_report(rep, label="analytics-only.json")
    assert errs, "full-inventory checker must reject reports without FDD engines"
    assert any("rules_executed" in e or "FDD engines" in e for e in errs)


def test_stress_gate_fails_on_sql_cross_engine_divergence():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from stress import engines_disagree  # noqa: E402

    ref = {
        "R1": [{"equipment_id": "e1", "fault_hours": 1.0}],
    }
    other = {
        "R1": [{"equipment_id": "e1", "fault_hours": 2.0}],
    }
    bad = engines_disagree({"duckdb-py": ref, "datafusion": other}, "datafusion", ref_engine="duckdb-py")
    assert bad, "expected fault_hours mismatch to fail the gate"
