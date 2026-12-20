"""Reject non-generic identifiers in conformance bundle bytes (no org/app/customer names)."""
from __future__ import annotations

import re
from pathlib import Path

# Lowercase substrings that must not appear in shipped bundle text (synthetic-only contract).
_FORBIDDEN = (
    "normal framework",
    "normalframework",
    "nf-console",
    "haystack.org/project",
    "bbartling",
    "customer-",
    "acme",
    "contoso",
    "tailscale",
)

# Allow Open-FDD namespace IRIs and GitHub issue paths only in manifest baseline_sha comments — not in data fixtures.
_DATA_GLOBS = (
    "manifest.json",
    "reference_dataset/**",
    "engineering_oracle_v1/**",
    "consumer_integration_v1/**",
    "rdf_reference/**",
)


def scan_bundle_tree(bundle_dir: Path) -> list[str]:
    problems: list[str] = []
    for pattern in _DATA_GLOBS:
        for path in sorted(bundle_dir.glob(pattern)):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8").lower()
            for needle in _FORBIDDEN:
                if needle in text:
                    problems.append(f"{path.relative_to(bundle_dir)}: forbidden token {needle!r}")
            if re.search(r"\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b", text):
                problems.append(f"{path.relative_to(bundle_dir)}: email-like token")
    return problems
