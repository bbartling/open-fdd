"""CLI entry for bindings-parity CI inventory (#2119 checkbox 3)."""
from __future__ import annotations

import argparse
import json
import sys

from open_fdd.rdf_bindings.bindings_parity import CASE_IDS, inventory_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RDF bindings parity harness inventory")
    parser.add_argument("--inventory", action="store_true", help="Print case catalog JSON and exit 0")
    args = parser.parse_args(argv)
    if args.inventory:
        payload = json.loads(inventory_json())
        sys.stdout.write(json.dumps({"ok": True, "case_count": len(CASE_IDS), **payload}, indent=2))
        sys.stdout.write("\n")
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

