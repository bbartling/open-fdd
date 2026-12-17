#!/usr/bin/env python3
"""Assert three-engine stress JSON meets the full-inventory gate (#1835)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from open_fdd.parity.three_engine_gate import gate_summary_lines, validate_stress_report  # noqa: E402


def main() -> int:
    paths = [Path(p) for p in sys.argv[1:]]
    if not paths:
        print("usage: three_engine_stress_check.py stress1.json [stress2.json ...]", file=sys.stderr)
        return 2
    rc = 0
    for p in paths:
        rep = json.loads(p.read_text(encoding="utf-8"))
        print(gate_summary_lines(rep)[0])
        for err in validate_stress_report(rep, label=str(p)):
            print(f"FAIL {err}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
