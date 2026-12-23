#!/usr/bin/env python3
"""Fail when ``open_fdd/`` differs from an already published package that carries the same version.

PyPI releases are the ``open-fdd-vX.Y.Z`` tags. If the tag for the version in ``pyproject.toml`` exists, the packaged tree
must equal it; otherwise two different trees would both call themselves that version. Bump ``project.version`` to fix.

    python3 scripts/check_package_version.py [--fetch]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _git(*args: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def changed_files(root: Path = ROOT) -> tuple[str, list[str]]:
    """The declared version and the packaged files that differ from its release tag (none when it is unpublished)."""
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    tag = f"refs/tags/open-fdd-v{version}"
    if _git("rev-parse", "--verify", "--quiet", tag, root=root).returncode:
        return version, []
    diff = _git("diff", "--name-only", tag, "--", "open_fdd", root=root)
    if diff.returncode:
        raise RuntimeError(diff.stderr.strip())
    return version, diff.stdout.split()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="fetch the release tags first (shallow CI checkouts)")
    args = ap.parse_args(argv)
    if args.fetch:
        fetched = _git("fetch", "--quiet", "--depth=1", "origin", "refs/tags/open-fdd-v*:refs/tags/open-fdd-v*", root=ROOT)
        if fetched.returncode:
            raise SystemExit(f"could not fetch the release tags: {fetched.stderr.strip()}")
    version, changed = changed_files()
    if changed:
        print(f"open-fdd {version} is already released, but open_fdd/ differs from it in {len(changed)} files:", file=sys.stderr)
        print("\n".join(f"  {name}" for name in changed[:10]), file=sys.stderr)
        print("Bump project.version in pyproject.toml.", file=sys.stderr)
        return 1
    print(f"package version {version} OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
