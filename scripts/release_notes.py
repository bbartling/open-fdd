#!/usr/bin/env python3
"""Write the GitHub release notes for an app tag from CHANGELOG.md.

The notes are the CHANGELOG section of the version, then the asset checksums and the compare link. A tag whose
version has no section, or an empty one, fails, so a release is never published without notes.

    python3 scripts/release_notes.py v5.1.0 --sums build/dist/SHA256SUMS --out build/release-notes.md
    python3 scripts/release_notes.py --check     # the section for VERSION exists and is not empty
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/bbartling/open-fdd"


def section(changelog: str, version: str) -> str:
    """Return the body of `## <version>` (a heading may add a suffix such as a date), without the heading."""
    lines = changelog.splitlines()
    head = re.compile(r"^## " + re.escape(version) + r"(?:\s|$)")
    start = next((i for i, line in enumerate(lines) if head.match(line)), None)
    if start is None:
        raise SystemExit(f"CHANGELOG.md has no '## {version}' section")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    body = "\n".join(lines[start + 1:end]).strip()
    if not body:
        raise SystemExit(f"CHANGELOG.md section '## {version}' is empty")
    return body


def previous_tag(tag: str) -> str | None:
    """The newest app tag `vX.Y.Z` merged before `tag`, or None."""
    try:
        out = subprocess.run(["git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", f"{tag}^"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return out or None


def sums_table(path: Path) -> str:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2:
            rows.append(f"| `{parts[1].lstrip('*')}` | `{parts[0]}` |")
    if not rows:
        raise SystemExit(f"{path} lists no checksums")
    return "\n".join(["| File | SHA-256 |", "|---|---|", *rows])


def notes(tag: str, changelog: str, sums: Path | None, prev: str | None) -> str:
    version = tag[1:] if tag.startswith("v") else tag
    parts = [section(changelog, version)]
    if sums is not None:
        parts.append("## Downloads\n\n" + sums_table(sums))
    links = [f"[CHANGELOG.md]({REPO_URL}/blob/{tag}/CHANGELOG.md)"]
    if prev:
        links.append(f"[Compare {prev}...{tag}]({REPO_URL}/compare/{prev}...{tag})")
    parts.append("Full details: " + " | ".join(links))
    return "\n\n".join(parts) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tag", nargs="?", help="app tag, e.g. v5.1.0")
    ap.add_argument("--sums", type=Path, help="SHA256SUMS of the release assets")
    ap.add_argument("--out", type=Path, help="write the notes here (default: stdout)")
    ap.add_argument("--check", action="store_true", help="check that VERSION has a non-empty CHANGELOG section")
    a = ap.parse_args()
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    if a.check:
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        section(changelog, version)
        print(f"CHANGELOG.md has notes for {version}")
        return 0
    if not a.tag:
        ap.error("a tag is required unless --check is given")
    text = notes(a.tag, changelog, a.sums, previous_tag(a.tag))
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
