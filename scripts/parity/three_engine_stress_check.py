#!/usr/bin/env python3
"""Assert three-engine stress JSON meets the full-inventory gate (#1835)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from open_fdd.parity.three_engine_gate import coverage_from_stress_report, gate_summary_lines  # noqa: E402


def main() -> int:
    paths = [Path(p) for p in sys.argv[1:]]
    if not paths:
        print("usage: three_engine_stress_check.py stress1.json [stress2.json ...]", file=sys.stderr)
        return 2
    rc = 0
    for p in paths:
        rep = json.loads(p.read_text(encoding="utf-8"))
        print(gate_summary_lines(rep)[0])
        miss = rep.get("missing_rules_by_engine") or {}
        if any(miss.values()):
            print(f"FAIL {p}: missing rules {miss}", file=sys.stderr)
            rc = 1
        cross = rep.get("sql_cross_engine_mismatches") or {}
        if any(cross.values()):
            print(f"FAIL {p}: sql cross-engine {cross}", file=sys.stderr)
            rc = 1
        an = rep.get("analytics") or {}
        if an.get("engines") != ["duckdb", "datafusion"]:
            print(f"FAIL {p}: analytics engines {an.get('engines')}", file=sys.stderr)
            rc = 1
        if (an.get("counts") or {}).get("match") != 22:
            print(f"FAIL {p}: analytics match count", file=sys.stderr)
            rc = 1
        coverage_from_stress_report(rep)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
