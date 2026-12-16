#!/usr/bin/env python3
"""Fail when tracked OAT-METEO rule sources (.sql / .py) do not end with a newline."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Guard the shared-point rule sources this PR owns (avoid repo-wide legacy debt).
TRACKED_GLOBS = (
    "sql/fdd/postgres/fragments/oat_meteo_*.sql",
    "sql/fdd/postgres/rules/oat_meteo*.sql",
    "open_fdd/rules/oat_meteo*.py",
)


def tracked_paths() -> list[Path]:
    out: list[Path] = []
    for pattern in TRACKED_GLOBS:
        text = subprocess.check_output(
            ["git", "ls-files", "-z", pattern],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
        )
        for raw in text.split(b"\0"):
            if raw:
                out.append(ROOT / raw.decode("utf-8"))
    return sorted(set(out))


def main() -> int:
    bad: list[str] = []
    for path in tracked_paths():
        if not path.is_file():
            continue
        data = path.read_bytes()
        if not data or data.endswith(b"\n"):
            continue
        try:
            bad.append(path.relative_to(ROOT).as_posix())
        except ValueError:
            bad.append(path.as_posix())
    if bad:
        print("OAT-METEO .sql/.py sources must end with a newline:", file=sys.stderr)
        for name in bad:
            print(f"  {name}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
