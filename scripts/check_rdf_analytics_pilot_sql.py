#!/usr/bin/env python3
"""CI inventory: RDF analytics pilot authored SQL must stay within 10–20 lines."""
from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PILOT_DIR = ROOT / "sql" / "rdf_analytics" / "pilot"


def line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", action="store_true")
    args = parser.parse_args()
    if not args.inventory:
        parser.error("only --inventory is supported in this PR slice")
    failed = []
    for path in sorted(PILOT_DIR.glob("*.sql")):
        count = line_count(path)
        if count < 10 or count > 20:
            failed.append((path.name, count))
    if failed:
        for name, count in failed:
            print(f"FAIL {name}: {count} lines (required 10–20)")
        return 1
    print(f"OK {len(list(PILOT_DIR.glob('*.sql')))} pilot templates within 10–20 authored lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
