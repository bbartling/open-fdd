#!/usr/bin/env python3
"""Assert three-engine stress JSON meets the full-inventory gate (#1835)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from open_fdd.parity.three_engine_coverage import (  # noqa: E402
    ANALYTICS_QUERY_COUNT,
    FAULT_RULE_COUNT,
    analytics_query_names,
)
from open_fdd.parity.three_engine_gate import coverage_from_stress_report, gate_summary_lines  # noqa: E402

_REQUIRED_RULE_ENGINES = frozenset({"duckdb-py", "datafusion"})
_REQUIRED_ANALYTICS_ENGINES = ("duckdb", "datafusion")
_VERDICT_KEYS = frozenset(
    {"compared", "matched", "known_divergent", "unexpected", "unexpected_rules", "ok"}
)


def validate_report(rep: dict, *, label: str) -> list[str]:
    """Return human-readable failures; empty list means the report is admissible."""
    errs: list[str] = []
    engines = set(rep.get("engines") or [])
    if not _REQUIRED_RULE_ENGINES <= engines:
        errs.append(f"{label}: FDD engines missing (have {sorted(engines)}, need duckdb-py+datafusion)")
    rex = rep.get("rules_executed_by_engine") or {}
    if not rex:
        errs.append(f"{label}: rules_executed_by_engine missing (analytics-only reports are rejected)")
    for eng in _REQUIRED_RULE_ENGINES:
        if int(rex.get(eng, 0)) < FAULT_RULE_COUNT:
            errs.append(f"{label}: {eng} executed {rex.get(eng, 0)}/{FAULT_RULE_COUNT} rules")
    if "missing_rules_by_engine" not in rep:
        errs.append(f"{label}: missing_rules_by_engine absent")
    if "sql_cross_engine_mismatches" not in rep:
        errs.append(f"{label}: sql_cross_engine_mismatches absent")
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
        if compared != matched + len(verdict.get("unexpected_rules") or []) + known:
            errs.append(
                f"{label}: verdict counts inconsistent "
                f"(compared={compared} matched={matched} known_divergent={known} unexpected={unexpected})"
            )
        if verdict.get("ok") is not True:
            errs.append(f"{label}: verdict ok is not true")
        ids = rep.get("pandas_compared_rule_ids")
        if not isinstance(ids, list):
            errs.append(f"{label}: pandas_compared_rule_ids missing")
        elif len(ids) != compared:
            errs.append(f"{label}: pandas_compared_rule_ids length {len(ids)} != verdict compared {compared}")
        status = rep.get("pandas_per_rule_status")
        if not isinstance(status, dict):
            errs.append(f"{label}: pandas_per_rule_status missing")
        elif isinstance(ids, list) and set(status) != set(ids):
            errs.append(f"{label}: pandas_per_rule_status keys do not match compared rule ids")
        rc = int(rep.get("rules_compared", compared))
        if rc != compared:
            errs.append(f"{label}: rules_compared {rc} != verdict.compared {compared}")

    miss = rep.get("missing_rules_by_engine") or {}
    if any(miss.values()):
        errs.append(f"{label}: missing rule ids {miss}")
    cross = rep.get("sql_cross_engine_mismatches") or {}
    if any(cross.values()):
        errs.append(f"{label}: sql cross-engine mismatches {cross}")
    an = rep.get("analytics") or {}
    if an.get("engines") != list(_REQUIRED_ANALYTICS_ENGINES):
        errs.append(f"{label}: analytics engines {an.get('engines')}")
    if (an.get("counts") or {}).get("match") != ANALYTICS_QUERY_COUNT:
        errs.append(f"{label}: analytics match count {(an.get('counts') or {}).get('match')}")
    aq = an.get("queries") or {}
    expected_analytics = analytics_query_names()
    missing_q = sorted(set(expected_analytics) - set(aq))
    if missing_q:
        errs.append(f"{label}: analytics queries missing ids {missing_q[:5]}{'...' if len(missing_q) > 5 else ''}")
    for name in expected_analytics:
        q = aq.get(name)
        if not q or q.get("verdict") == "skipped":
            if name not in (an.get("skipped") or {}):
                errs.append(f"{label}: analytics query {name} missing or not measured")
            continue
        eng_map = q.get("engines") or {}
        for eng in _REQUIRED_ANALYTICS_ENGINES:
            row = eng_map.get(eng)
            if not row or row.get("verdict") not in ("match", "mismatch", "error"):
                errs.append(f"{label}: analytics {name} on {eng} missing per-engine verdict")
    c = coverage_from_stress_report(rep)
    if c.rules_executed < FAULT_RULE_COUNT:
        errs.append(f"{label}: coverage rules_executed {c.rules_executed}/{FAULT_RULE_COUNT}")
    if c.analytics_parity != ANALYTICS_QUERY_COUNT:
        errs.append(f"{label}: coverage analytics parity {c.analytics_parity}/{ANALYTICS_QUERY_COUNT}")
    return errs


def main() -> int:
    paths = [Path(p) for p in sys.argv[1:]]
    if not paths:
        print("usage: three_engine_stress_check.py stress1.json [stress2.json ...]", file=sys.stderr)
        return 2
    rc = 0
    for p in paths:
        rep = json.loads(p.read_text(encoding="utf-8"))
        print(gate_summary_lines(rep)[0])
        for err in validate_report(rep, label=str(p)):
            print(f"FAIL {err}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
