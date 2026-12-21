#!/usr/bin/env python3
"""Copy sql/fdd/schema/rdf_projection.sql into the wheel mirror (open_fdd/data/rdf_projection.sql).

    python3 scripts/nf/build_rdf_projection_schema.py
    python3 scripts/nf/build_rdf_projection_schema.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "sql/fdd/schema/rdf_projection.sql"
COPY = ROOT / "open_fdd/data/rdf_projection.sql"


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
        if not COPY.is_file() or lf(COPY.read_bytes()) != data:
            raise SystemExit(f"stale {COPY.relative_to(ROOT)} (run build_rdf_projection_schema.py)")
        return 0
    COPY.write_bytes(data)
    print(f"wrote {COPY.relative_to(ROOT)} sha256={hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
