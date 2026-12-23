#!/usr/bin/env python3
"""Core stays vendor neutral: no platform app, no JavaScript, nothing from Node (#2073).

The inventory is plans/minimal-core-boundary.json. Run from CI on every pull request:

  python3 scripts/check_minimal_core_boundary.py --check
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BOUNDARY = ROOT / "plans" / "minimal-core-boundary.json"
NODE_IN_WORKFLOW = re.compile(r"setup-node|\bnpm (ci|install|run|test|audit)\b|\bnode --test\b")


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [name for name in out.decode("utf-8").split("\0") if name and (ROOT / name).exists()]


def check(boundary: dict, files: list[str], workflows: dict[str, str]) -> list[str]:
    problems = [f"missing from core: {path}" for path in boundary["required"]
                if not any(name == path or name.startswith(path + "/") for name in files)]
    for name in files:
        path = PurePosixPath(name)
        if name in boundary["allowed"]:
            continue
        if (
            name.startswith(tuple(boundary["forbidden_paths"]))
            or path.suffix in boundary["forbidden_suffixes"]
            or path.name in boundary["forbidden_names"]
        ):
            problems.append(f"platform code does not belong in core: {name}")
    problems += [f"{name} uses Node" for name, text in workflows.items() if NODE_IN_WORKFLOW.search(text)]
    return problems


def repository_problems() -> list[str]:
    boundary = json.loads(BOUNDARY.read_text(encoding="utf-8"))
    workflows = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / ".github/workflows").glob("*.yml")}
    return check(boundary, tracked_files(), workflows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="exit 1 on a problem (the default behaviour)")
    parser.parse_args(argv)
    problems = repository_problems()
    for line in problems:
        print(line, file=sys.stderr)
    if not problems:
        print("core boundary: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
