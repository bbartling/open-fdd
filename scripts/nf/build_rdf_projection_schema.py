#!/usr/bin/env python3
"""Copy Gate 0 portable DDL into wheel mirror and NF schema path.

Canonical source: ``open_fdd/rdf_bindings/contract/rdf_tables_portable.sql`` (#2138).

    python3 scripts/nf/build_rdf_projection_schema.py
    python3 scripts/nf/build_rdf_projection_schema.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "open_fdd/rdf_bindings/contract/rdf_tables_portable.sql"
MIRRORS = (
    ROOT / "open_fdd/data/rdf_projection.sql",
    ROOT / "sql/fdd/schema/rdf_projection.sql",
)


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if not SOURCE.is_file():
        raise SystemExit(f"missing source {SOURCE}")
    data = lf(SOURCE.read_bytes())
    if args.check:
        for copy in MIRRORS:
            if not copy.is_file() or lf(copy.read_bytes()) != data:
                rel = copy.relative_to(ROOT)
                raise SystemExit(f"stale {rel} (run build_rdf_projection_schema.py)")
        return 0
    for copy in MIRRORS:
        copy.write_bytes(data)
        print(f"wrote {copy.relative_to(ROOT)} sha256={hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
