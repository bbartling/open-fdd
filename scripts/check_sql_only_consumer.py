#!/usr/bin/env python3
"""Clean SQL-only consumer CI (#2119): distributed artifacts, full inventory, no RDF path.

  python3 scripts/check_sql_only_consumer.py --inventory
  python3 scripts/check_sql_only_consumer.py --check
  python3 scripts/check_sql_only_consumer.py --minimal-pandas --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from open_fdd.architecture.sql_only_consumer import (  # noqa: E402
    evaluate_sql_only_consumer,
    expected_analytics_ids,
    expected_fdd_rule_ids,
    run_minimal_pandas_fc1,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 when the consumer proof fails")
    ap.add_argument("--inventory", action="store_true", help="print JSON inventory (ids and row counts)")
    ap.add_argument(
        "--minimal-pandas",
        action="store_true",
        help="run the minimal open-fdd[oracle] pandas subset only (no DuckDB extra; separate CI job)",
    )
    ap.add_argument(
        "--strict-packages",
        action="store_true",
        help="require RDF/Shifty packages to be absent (set OPENFDD_SQL_CONSUMER_STRICT_PACKAGES=1)",
    )
    args = ap.parse_args(argv)
    if args.strict_packages:
        import os

        os.environ["OPENFDD_SQL_CONSUMER_STRICT_PACKAGES"] = "1"

    if args.minimal_pandas:
        problems = run_minimal_pandas_fc1()
        payload = {
            "mode": "minimal_pandas",
            "fdd_rule_ids_sample": ["FC1"],
            "wheel_pack_fc1": "FC1" in expected_fdd_rule_ids(),
            "ok": not problems,
            "problems": problems,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if args.check and problems else 0

    report = evaluate_sql_only_consumer()
    if args.inventory or not args.check:
        inv = report.inventory_dict()
        inv["catalog_counts"] = {
            "fdd_rules": len(expected_fdd_rule_ids()),
            "analytics": len(expected_analytics_ids()),
            "combined": len(expected_fdd_rule_ids()) + len(expected_analytics_ids()),
        }
        print(json.dumps(inv, indent=2, sort_keys=True))
    if args.check and not report.ok:
        for p in report.problems[:20]:
            print(p, file=sys.stderr)
        if len(report.problems) > 20:
            print(f"... +{len(report.problems) - 20} more", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
