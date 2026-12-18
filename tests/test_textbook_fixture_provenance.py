"""Pinned textbook pilot lines must match git-at-release_sha expansion (token semantics)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from textbook_fixture_expand import (  # noqa: E402
    expanded_fault_lines_at_sha,
    sql_normalized_tokens,
)


def _ensure_commit_fetch(sha: str) -> None:
    """Shallow PR checkouts may omit ``release_sha``; fetch that commit once if needed."""
    if (
        subprocess.run(["git", "cat-file", "-e", sha], cwd=ROOT, capture_output=True).returncode
        == 0
    ):
        return
    subprocess.check_call(["git", "fetch", "--depth", "1", "origin", sha], cwd=ROOT)

FIXTURES = ROOT / "tests" / "fixtures" / "textbook_pilot_expanded_lines.json"

# Authored clarity on the branch changes the expanded token stream vs monolithic SQL at
# ``release_sha`` without changing fault math (parity + line-pinned tests cover those).
_TOKEN_PROVENANCE_EXEMPT = frozenset(
    {
        "reset1_sat_oa_reset.sql",
        "util_interval_fault.sql",
    }
)

PILOT_RULES = tuple(json.loads(FIXTURES.read_text(encoding="utf-8"))["fault"].keys())


def _fixture_doc() -> dict:
    return json.loads(FIXTURES.read_text(encoding="utf-8"))


@pytest.mark.parametrize("rule", [r for r in PILOT_RULES if r not in _TOKEN_PROVENANCE_EXEMPT])
def test_pinned_fault_tokens_match_release_sha_expansion(rule: str):
    doc = _fixture_doc()
    sha = doc["release_sha"]
    _ensure_commit_fetch(sha)
    pinned = doc["fault"][rule]
    at_sha = expanded_fault_lines_at_sha(rule, sha)
    assert sql_normalized_tokens(pinned) == sql_normalized_tokens(
        at_sha
    ), f"{rule}: pinned fixture must match git expansion at {sha[:8]}"


def test_fixture_generator_can_expand_all_pilots_at_release_sha():
    """Reproducibility hook: every pilot rule template exists at ``release_sha``."""
    doc = _fixture_doc()
    sha = doc["release_sha"]
    _ensure_commit_fetch(sha)
    for rule in PILOT_RULES:
        expanded_fault_lines_at_sha(rule, sha)
