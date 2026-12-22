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
        "fan_runtime_hours.sql",
        "reset1_sat_oa_reset.sql",
        "util_interval_fault.sql",
    }
)

# Sibling slice pins (#2112 / #2116 JSON) are not release_sha template expansions.
_SLICE_SNAPSHOT_RULES = frozenset(
    {
        "cw_apr_1.sql",
        "cw_fan_1.sql",
        "cw_opt_1.sql",
        "hp1_discharge_cold.sql",
        "hw_oat_1.sql",
        "oat_meteo_fault.sql",
        "reset1_sat_oa_reset.sql",
        "sched1_unoccupied_runtime.sql",
        "sched247_always_on.sql",
        "sched_motor_offhrs.sql",
        "short_cycle.sql",
        "util_interval_fault.sql",
        "util_monthly_fault.sql",
        "wx1_oa_spike.sql",
        "vav1_comfort_fault.sql",
        "vav2_night_setback.sql",
        "vav3_excessive_reheat.sql",
        "vav4_damper_full_open.sql",
        "vav5_airflow_bias.sql",
        "vav6_reheat_free_cool.sql",
        "vav7_min_airflow.sql",
        "vav_ahu_leave.sql",
        "vav_reheat.sql",
        "vav_reheat_leak.sql",
        "zone_co2_hi.sql",
        "zone_rh.sql",
        "zone_temp_sp.sql",
        "zone_comfort_pct.sql",
        "trim1_duct_static.sql",
        "trim3_hwst.sql",
        "trim4_chw_reset.sql",
    }
)

PILOT_RULES = tuple(json.loads(FIXTURES.read_text(encoding="utf-8"))["fault"].keys())
_PROVENANCE_RULES = tuple(
    r
    for r in PILOT_RULES
    if r not in _TOKEN_PROVENANCE_EXEMPT and r not in _SLICE_SNAPSHOT_RULES
)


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


def _provenance_sha(doc: dict, rule: str) -> str:
    overrides = doc.get("fault_provenance_sha") or {}
    return overrides.get(rule, doc["release_sha"])


def test_fixture_release_sha_contains_2115_textbook_fragments():
    """``release_sha`` must be a commit that includes #2115 textbook meta SQL (not pre-merge baseline)."""
    doc = _fixture_doc()
    sha = doc["release_sha"]
    _ensure_commit_object(sha)
    for frag in ("textbook_fan_runtime_hold.sql", "textbook_xs_mix_operating.sql"):
        path = f"sql/fdd/postgres/fragments/{frag}"
        assert (
            subprocess.run(["git", "cat-file", "-e", f"{sha}:{path}"], cwd=ROOT, capture_output=True).returncode
            == 0
        ), f"missing {path} at fixture release_sha {sha[:12]}"


def test_sql_normalized_tokens_distinguish_pg_cast_from_single_colon():
    cast = sql_normalized_tokens(["SELECT NULL::double precision AS x"])
    single = sql_normalized_tokens(["SELECT NULL:double precision AS x"])
    assert cast != single
    assert "::" in cast


@pytest.mark.parametrize("rule", _PROVENANCE_RULES)
def test_pinned_fault_tokens_match_release_sha_expansion(rule: str):
    doc = _fixture_doc()
    sha = _provenance_sha(doc, rule)
    _ensure_commit_object(sha)
    pinned = doc["fault"][rule]
    at_sha = expanded_fault_lines_at_sha(rule, sha)
    assert sql_normalized_tokens(pinned) == sql_normalized_tokens(
        at_sha
    ), f"{rule}: pinned fixture must match git expansion at {sha[:8]}"


def test_fixture_metadata_independent_of_manifest_env(monkeypatch):
    """``OPENFDD_MANIFEST_BASE_REF`` (PR base / push BEFORE) must not move textbook fixture metadata."""
    import gen_textbook_pilot_fixtures as gen

    meta_keys = ("release_ref", "release_sha", "fault_provenance_sha")
    manifest_refs = (
        "237540c75c95814ae681c2b0a05159874dc6bd7e",
        "9f2a5ee598c66ea735595bf7ec130071890a8b58",
        "368b7f29898a4b4802e2bd89ca845582caf59f25",
        None,
    )
    snapshots: list[dict] = []
    for ref in manifest_refs:
        if ref:
            monkeypatch.setenv("OPENFDD_MANIFEST_BASE_REF", ref)
        else:
            monkeypatch.delenv("OPENFDD_MANIFEST_BASE_REF", raising=False)
        gen.clear_release_ref_cache()
        built = gen.build_doc()
        snapshots.append({key: built.get(key) for key in meta_keys})
    baseline = snapshots[0]
    for i, snap in enumerate(snapshots[1:], start=1):
        assert snap == baseline, f"metadata drift between manifest env variants (index {i})"


def test_fixture_check_detects_sql_token_payload_change():
    import gen_textbook_pilot_fixtures as gen

    have = _fixture_doc()
    doc = gen.build_doc()
    assert gen._fixture_payload(have) == gen._fixture_payload(doc)
    rule = "econ1_stuck_closed.sql"
    mutated = json.loads(json.dumps(have))
    mutated["fault"][rule] = [*have["fault"][rule], "SELECT 1"]
    assert gen._fixture_payload(have) != gen._fixture_payload(mutated)


def test_fixture_generator_can_expand_all_pilots_at_release_sha():
    """Reproducibility hook: every pilot rule template exists at ``release_sha``."""
    doc = _fixture_doc()
    sha = doc["release_sha"]
    _ensure_commit_object(sha)
    for rule in PILOT_RULES:
        expanded_fault_lines_at_sha(rule, sha)
