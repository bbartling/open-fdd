#!/usr/bin/env python3
"""CI gate for the 5.2.0 architecture scorecard and database complexity budget (#2118 / #2119).

  python3 scripts/check_architecture_scorecard.py --check
  python3 scripts/check_architecture_scorecard.py --inventory
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from open_fdd.architecture.scorecard import evaluate_scorecard, load_manifest  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 when any criterion fails")
    ap.add_argument("--inventory", action="store_true", help="print JSON inventory")
    args = ap.parse_args(argv)
    report = evaluate_scorecard()
    if args.inventory or not args.check:
        payload = {
            "inventory": report.inventory,
            "criteria": {str(k): v for k, v in sorted(report.criteria.items())},
            "ok": report.ok,
            "budgets": load_manifest()["budgets"],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    if args.check and not report.ok:
        print(report.summary(), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
