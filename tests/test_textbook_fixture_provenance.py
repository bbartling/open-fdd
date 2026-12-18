"""Pinned textbook pilot lines must match git-at-release_sha expansion (token semantics)."""
from __future__ import annotations

import json
import os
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


def _git_object_available(sha: str) -> bool:
    return (
        subprocess.run(["git", "cat-file", "-e", sha], cwd=ROOT, capture_output=True).returncode
        == 0
    )


def _ensure_commit_object(sha: str) -> None:
    """Use local git objects only; fetch only when OPENFDD_FIXTURE_GIT_FETCH=1 (network)."""
    if _git_object_available(sha):
        return
    ref = subprocess.run(
        ["git", "rev-parse", "--verify", f"{sha}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if ref.returncode == 0 and _git_object_available(ref.stdout.strip()):
        return
    if os.environ.get("OPENFDD_FIXTURE_GIT_FETCH", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        subprocess.check_call(["git", "fetch", "--depth", "1", "origin", sha], cwd=ROOT)
        if _git_object_available(sha):
            return
    pytest.skip(
        f"release_sha {sha[:12]} not in local object database "
        "(shallow checkout); set OPENFDD_FIXTURE_GIT_FETCH=1 to fetch from origin"
    )


def _fixture_doc() -> dict:
    return json.loads(FIXTURES.read_text(encoding="utf-8"))


def test_generator_checkout_and_release_capture_use_separate_paths():
    sys.path.insert(0, str(ROOT))
    from scripts.textbook_pilot_fixture_lib import CHECKOUT_OUT, RELEASE_CAPTURE_OUT

    assert CHECKOUT_OUT != RELEASE_CAPTURE_OUT
    assert CHECKOUT_OUT.name == "textbook_pilot_expanded_lines.json"
    assert RELEASE_CAPTURE_OUT.name == "textbook_pilot_release_at_sha_expanded_lines.json"


def test_sql_normalized_tokens_distinguish_pg_cast_from_single_colon():
    cast = sql_normalized_tokens(["SELECT NULL::double precision AS x"])
    single = sql_normalized_tokens(["SELECT NULL:double precision AS x"])
    assert cast != single
    assert "::" in cast


@pytest.mark.parametrize("rule", [r for r in PILOT_RULES if r not in _TOKEN_PROVENANCE_EXEMPT])
def test_pinned_fault_tokens_match_release_sha_expansion(rule: str):
    doc = _fixture_doc()
    sha = doc["release_sha"]
    _ensure_commit_object(sha)
    pinned = doc["fault"][rule]
    at_sha = expanded_fault_lines_at_sha(rule, sha)
    assert sql_normalized_tokens(pinned) == sql_normalized_tokens(
        at_sha
    ), f"{rule}: pinned fixture must match git expansion at {sha[:8]}"


def test_fixture_generator_can_expand_all_pilots_at_release_sha():
    """Reproducibility hook: every pilot rule template exists at ``release_sha``."""
    doc = _fixture_doc()
    sha = doc["release_sha"]
    _ensure_commit_object(sha)
    for rule in PILOT_RULES:
        expanded_fault_lines_at_sha(rule, sha)
