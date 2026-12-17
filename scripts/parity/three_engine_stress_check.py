#!/usr/bin/env python3
"""Assert three-engine stress JSON meets the full-inventory gate (#1835)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from open_fdd.parity.three_engine_coverage import FAULT_RULE_COUNT  # noqa: E402
from open_fdd.parity.three_engine_gate import coverage_from_stress_report, gate_summary_lines  # noqa: E402

_REQUIRED_RULE_ENGINES = frozenset({"duckdb-py", "datafusion"})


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
    if "verdict" not in rep:
        errs.append(f"{label}: pandas verdict block missing")
    miss = rep.get("missing_rules_by_engine") or {}
    if any(miss.values()):
        errs.append(f"{label}: missing rule ids {miss}")
    cross = rep.get("sql_cross_engine_mismatches") or {}
    if any(cross.values()):
        errs.append(f"{label}: sql cross-engine mismatches {cross}")
    an = rep.get("analytics") or {}
    if an.get("engines") != ["duckdb", "datafusion"]:
        errs.append(f"{label}: analytics engines {an.get('engines')}")
    if (an.get("counts") or {}).get("match") != 22:
        errs.append(f"{label}: analytics match count {(an.get('counts') or {}).get('match')}")
    c = coverage_from_stress_report(rep)
    if c.rules_executed < FAULT_RULE_COUNT:
        errs.append(f"{label}: coverage rules_executed {c.rules_executed}/{FAULT_RULE_COUNT}")
    if c.analytics_parity != 22:
        errs.append(f"{label}: coverage analytics parity {c.analytics_parity}/22")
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
