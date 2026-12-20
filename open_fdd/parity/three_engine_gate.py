"""Three-engine full-inventory gate helpers (#1835 slice D, Codex review)."""
from __future__ import annotations

from typing import Any, Mapping

from open_fdd.parity.pandas_ref import twin_rule_ids
from open_fdd.parity.three_engine_coverage import (
    ANALYTICS_QUERY_COUNT,
    FAULT_RULE_COUNT,
    CoverageCounts,
    analytics_query_names,
    fault_rule_ids,
)

_REQUIRED_RULE_ENGINES = frozenset({"duckdb-py", "datafusion"})
_REQUIRED_ANALYTICS_ENGINES = ("duckdb", "datafusion")
_VERDICT_KEYS = frozenset(
    {"compared", "matched", "known_divergent", "unexpected", "unexpected_rules", "ok", "row_set_mismatches"}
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
    cross_entry = mism.get("duckdb-py_vs_datafusion")
    sql_ok = isinstance(cross_entry, list) and len(cross_entry) == 0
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


def validate_stress_report(rep: dict, *, label: str = "report") -> list[str]:
    """Return human-readable failures; empty list means the report is admissible."""
    errs: list[str] = []
    twins, no_twin = twin_rule_ids()
    twin_set = set(twins)
    catalog = set(fault_rule_ids())
    engines = set(rep.get("engines") or [])
    if not _REQUIRED_RULE_ENGINES <= engines:
        errs.append(f"{label}: FDD engines missing (have {sorted(engines)}, need duckdb-py+datafusion)")
    rex = rep.get("rules_executed_by_engine") or {}
    if not rex:
        errs.append(f"{label}: rules_executed_by_engine missing (analytics-only reports are rejected)")
    for eng in _REQUIRED_RULE_ENGINES:
        if int(rex.get(eng, 0)) < FAULT_RULE_COUNT:
            errs.append(f"{label}: {eng} executed {rex.get(eng, 0)}/{FAULT_RULE_COUNT} rules")
    sql_err = rep.get("sql_errors")
    if sql_err:
        errs.append(f"{label}: sql_errors {sql_err!r}")
    miss_map = rep.get("missing_rules_by_engine")
    if not isinstance(miss_map, dict):
        errs.append(f"{label}: missing_rules_by_engine absent or not a dict")
    else:
        for eng in sorted(_REQUIRED_RULE_ENGINES):
            if eng not in miss_map:
                errs.append(f"{label}: missing_rules_by_engine missing key {eng!r}")
            elif not isinstance(miss_map[eng], list):
                errs.append(f"{label}: missing_rules_by_engine[{eng!r}] must be a list")
            elif miss_map[eng]:
                errs.append(f"{label}: missing rule ids for {eng}: {miss_map[eng]}")
    cross_map = rep.get("sql_cross_engine_mismatches")
    if not isinstance(cross_map, dict):
        errs.append(f"{label}: sql_cross_engine_mismatches absent")
    elif "duckdb-py_vs_datafusion" not in cross_map:
        errs.append(f"{label}: duckdb-py_vs_datafusion comparison entry missing")
    else:
        cross_lines = cross_map["duckdb-py_vs_datafusion"]
        if not isinstance(cross_lines, list):
            errs.append(f"{label}: duckdb-py_vs_datafusion must be a list of mismatch lines")
        elif cross_lines:
            errs.append(f"{label}: sql cross-engine mismatches duckdb-py_vs_datafusion: {cross_lines[:3]}")
    verdict = rep.get("verdict")
    if not isinstance(verdict, dict) or not verdict:
        errs.append(f"{label}: pandas verdict block missing or empty")
    elif not _VERDICT_KEYS <= set(verdict):
        errs.append(f"{label}: pandas verdict missing keys {sorted(_VERDICT_KEYS - set(verdict))}")
    else:
        compared = int(verdict["compared"])
        matched = int(verdict["matched"])
        known = int(verdict["known_divergent"])
        unexpected = int(verdict["unexpected"])
        unexpected_rules = list(verdict.get("unexpected_rules") or [])
        if compared != matched + len(unexpected_rules) + known:
            errs.append(
                f"{label}: verdict counts inconsistent "
                f"(compared={compared} matched={matched} known_divergent={known} unexpected={unexpected})"
            )
        if verdict.get("ok") is not True:
            errs.append(f"{label}: verdict ok is not true")
        row_set = verdict.get("row_set_mismatches") or []
        if row_set:
            errs.append(f"{label}: row-set mismatches {row_set[:5]}")
        ids = rep.get("pandas_compared_rule_ids")
        if not isinstance(ids, list):
            errs.append(f"{label}: pandas_compared_rule_ids missing")
        else:
            if len(ids) != compared:
                errs.append(f"{label}: pandas_compared_rule_ids length {len(ids)} != verdict compared {compared}")
            if len(ids) != len(set(ids)):
                errs.append(f"{label}: pandas_compared_rule_ids contain duplicates")
            bad_ids = sorted({rid for rid in ids if rid not in catalog or rid not in twin_set})
            if bad_ids:
                errs.append(f"{label}: pandas_compared_rule_ids invalid for twin inventory {bad_ids[:5]}")
            if compared != FAULT_RULE_COUNT:
                errs.append(f"{label}: pandas compared {compared}/{FAULT_RULE_COUNT} (full inventory required)")
            if matched != FAULT_RULE_COUNT:
                errs.append(f"{label}: pandas matched {matched}/{FAULT_RULE_COUNT}")
            if known != 0:
                errs.append(f"{label}: known_divergent {known} (zero exemptions required)")
            if no_twin:
                errs.append(f"{label}: rules without pandas twin {no_twin}")
        status = rep.get("pandas_per_rule_status")
        if not isinstance(status, dict):
            errs.append(f"{label}: pandas_per_rule_status missing")
        elif isinstance(ids, list):
            if set(status) != set(ids):
                errs.append(f"{label}: pandas_per_rule_status keys do not match compared rule ids")
            matched_n = sum(1 for s in status.values() if s == "matched")
            known_n = sum(1 for s in status.values() if s == "known_divergent")
            div_n = sum(1 for s in status.values() if s == "diverged")
            if matched_n != matched:
                errs.append(f"{label}: per-rule matched count {matched_n} != verdict.matched {matched}")
            if known_n != known:
                errs.append(f"{label}: per-rule known_divergent count {known_n} != verdict {known}")
            if div_n != unexpected:
                errs.append(f"{label}: per-rule diverged count {div_n} != verdict.unexpected {unexpected}")
            if set(unexpected_rules) != {r for r, s in status.items() if s == "diverged"}:
                errs.append(f"{label}: unexpected_rules disagree with per-rule diverged statuses")
            if any(s not in ("matched", "known_divergent", "diverged") for s in status.values()):
                errs.append(f"{label}: pandas_per_rule_status has unknown status values")
        rc = int(rep.get("rules_compared", compared))
        if rc != compared:
            errs.append(f"{label}: rules_compared {rc} != verdict.compared {compared}")

    an = rep.get("analytics") or {}
    if an.get("engines") != list(_REQUIRED_ANALYTICS_ENGINES):
        errs.append(f"{label}: analytics engines {an.get('engines')}")
    expected_analytics = analytics_query_names()
    aq = an.get("queries") or {}
    counts = an.get("counts") or {}
    measured_match = sum(1 for n in expected_analytics if (aq.get(n) or {}).get("verdict") == "match")
    if measured_match != ANALYTICS_QUERY_COUNT:
        errs.append(f"{label}: analytics measured match {measured_match}/{ANALYTICS_QUERY_COUNT}")
    if counts.get("match") != measured_match:
        errs.append(f"{label}: analytics counts.match {counts.get('match')} != measured {measured_match}")
    if counts.get("mismatch") or counts.get("error"):
        errs.append(f"{label}: analytics counts report mismatch/error {counts}")
    missing_q = sorted(set(expected_analytics) - set(aq))
    if missing_q:
        errs.append(f"{label}: analytics queries missing ids {missing_q[:5]}{'...' if len(missing_q) > 5 else ''}")
    for name in expected_analytics:
        q = aq.get(name)
        if not q or q.get("verdict") == "skipped":
            errs.append(f"{label}: analytics query {name} missing or not measured")
            continue
        if q.get("verdict") != "match":
            errs.append(f"{label}: analytics query {name} verdict {q.get('verdict')!r} (expected match)")
        eng_map = q.get("engines") or {}
        for eng in _REQUIRED_ANALYTICS_ENGINES:
            row = eng_map.get(eng)
            if not row or row.get("verdict") != "match":
                errs.append(f"{label}: analytics {name} on {eng} verdict {row and row.get('verdict')!r} (expected match)")
    c = coverage_from_stress_report(rep)
    if c.rules_executed < FAULT_RULE_COUNT:
        errs.append(f"{label}: coverage rules_executed {c.rules_executed}/{FAULT_RULE_COUNT}")
    if c.analytics_executed != ANALYTICS_QUERY_COUNT:
        errs.append(f"{label}: coverage analytics_executed {c.analytics_executed}/{ANALYTICS_QUERY_COUNT}")
    if c.analytics_parity != ANALYTICS_QUERY_COUNT:
        errs.append(f"{label}: coverage analytics parity {c.analytics_parity}/{ANALYTICS_QUERY_COUNT}")
    return errs


def gate_summary_lines(rep: dict) -> list[str]:
    """Human-readable executed / compared / matched lines for CI summaries (admits only validated reports)."""
    gate_errs = validate_stress_report(rep)
    if gate_errs:
        return [f"INVALID stress report: {gate_errs[0]}"]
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
