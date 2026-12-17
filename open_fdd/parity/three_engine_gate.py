"""Three-engine full-inventory gate helpers (#1835 slice D, Codex review)."""
from __future__ import annotations

from typing import Any, Mapping

from open_fdd.parity.three_engine_coverage import (
    ANALYTICS_QUERY_COUNT,
    FAULT_RULE_COUNT,
    CoverageCounts,
    analytics_query_names,
    fault_rule_ids,
)


def missing_rule_ids(engine_results: Mapping[str, Any], expected: list[str] | None = None) -> list[str]:
    """Rule ids absent from an engine result map (execution gap)."""
    expected = expected or fault_rule_ids()
    return sorted(set(expected) - set(engine_results or {}))


def coverage_from_stress_report(rep: dict) -> CoverageCounts:
    """Measured N/M from a ``stress.py`` JSON report (pandas + analytics + SQL engines)."""
    expected = fault_rule_ids()
    executed_map = rep.get("rules_executed_by_engine") or {}
    engine_list = list(rep.get("engines") or [])
    if not engine_list or not executed_map:
        return CoverageCounts(
            rules_executed=0,
            rules_total=FAULT_RULE_COUNT,
            rules_parity=0,
            analytics_executed=0,
            analytics_total=ANALYTICS_QUERY_COUNT,
            analytics_parity=int((rep.get("analytics") or {}).get("counts", {}).get("match", 0)),
            rules_compared_pandas=None,
            rules_matched_pandas=None,
            rules_sql_cross_matched=None,
        )
    rules_executed = FAULT_RULE_COUNT
    for eng in engine_list:
        miss = (rep.get("missing_rules_by_engine") or {}).get(eng) or []
        rules_executed = min(rules_executed, FAULT_RULE_COUNT - len(miss))
        if executed_map.get(eng, 0) < FAULT_RULE_COUNT:
            rules_executed = min(rules_executed, int(executed_map.get(eng, 0)))
    verdict = rep.get("verdict") or {}
    compared = int(verdict.get("compared", 0)) or None
    matched = int(verdict.get("matched", 0)) if compared else None
    analytics = rep.get("analytics") or {}
    aq = analytics.get("queries") or {}
    names = analytics_query_names()
    analytics_executed = sum(1 for n in names if n in aq and aq[n].get("verdict") != "skipped")
    analytics_parity = int((analytics.get("counts") or {}).get("match", 0))
    mism = rep.get("sql_cross_engine_mismatches") or {}
    sql_ok = all(not v for v in mism.values())
    rules_sql_cross = FAULT_RULE_COUNT if sql_ok and rules_executed == FAULT_RULE_COUNT else 0
    return CoverageCounts(
        rules_executed=rules_executed,
        rules_total=FAULT_RULE_COUNT,
        rules_parity=matched or rules_sql_cross,
        analytics_executed=analytics_executed,
        analytics_total=ANALYTICS_QUERY_COUNT,
        analytics_parity=analytics_parity,
        rules_compared_pandas=compared,
        rules_matched_pandas=matched,
        rules_sql_cross_matched=rules_sql_cross if mism else None,
    )


def gate_summary_lines(rep: dict) -> list[str]:
    """Human-readable executed / compared / matched lines for CI summaries."""
    c = coverage_from_stress_report(rep)
    v = rep.get("verdict") or {}
    lines = [c.summary_markdown()]
    lines.append(
        "Gate detail: "
        f"pandas compared={v.get('compared', 'n/a')} matched={v.get('matched', 'n/a')} "
        f"known_divergent={v.get('known_divergent', 'n/a')} unexpected={v.get('unexpected', 'n/a')}; "
        f"missing_rules_by_engine={rep.get('missing_rules_by_engine', {})}."
    )
    mism = rep.get("sql_cross_engine_mismatches") or {}
    if mism:
        n = sum(len(x) for x in mism.values())
        lines.append(f"SQL cross-engine mismatches: {n} lines across {list(mism)}.")
    return lines
