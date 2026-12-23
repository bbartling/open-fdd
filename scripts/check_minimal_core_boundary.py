#!/usr/bin/env python3
"""Minimal-core boundary and NF removal gate checks (#2073).

While host_artifact_contract.json reports nf_removal_compatibility_gate.status blocked,
this script requires every nf_host_transitional path in plans/minimal-core-boundary.json
to remain on disk. It does not delete or move NF trees; it prevents accidental early
removal before plugin-host compatibility is recorded on #2073 and #2119.

  python3 scripts/check_minimal_core_boundary.py --check
  python3 scripts/check_minimal_core_boundary.py --inventory
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOUNDARY = ROOT / "plans" / "minimal-core-boundary.json"
CONTRACT = ROOT / "open_fdd" / "data" / "host_artifact_contract.json"
SCHEMA_VERSION = "1.1.0"
CONTRACT_VERSION = "1.1.0"

FORBIDDEN_PROOF_TOKENS = (
    "cerl",
    "usace",
    "mody",
    "iroc",
    "slipstream",
    "blackstone",
    "kangasys",
    "phrc",
    "simplesense",
)
REQUIRED_EVIDENCE_ISSUE_MARKERS = ("/issues/2073", "/issues/2119")
_FULL_GIT_SHA = re.compile(r"^[0-9a-f]{40}$")


def _is_full_git_sha(val: object) -> bool:
    if not isinstance(val, str):
        return False
    return bool(_FULL_GIT_SHA.match(val.strip().lower()))


def _load(path: Path, label: str) -> dict:
    if not path.is_file():
        raise SystemExit(f"missing {label}: {path.relative_to(ROOT)}")
    return json.loads(path.read_text(encoding="utf-8"))


def _missing(paths: list[str], *, kind: str) -> list[str]:
    problems = []
    for rel in paths:
        p = ROOT / rel
        if not p.exists():
            problems.append(f"{kind} missing: {rel}")
    return problems


def _record_tested_shas_on_valid(record_on: object) -> list[str]:
    problems: list[str] = []
    if not isinstance(record_on, list):
        return ["host_artifact_contract: record_tested_shas_on must be a list of issue URLs"]
    urls = [u for u in record_on if isinstance(u, str) and u.strip()]
    for marker in REQUIRED_EVIDENCE_ISSUE_MARKERS:
        if not any(marker in u for u in urls):
            problems.append(f"host_artifact_contract: record_tested_shas_on missing URL for {marker}")
    return problems


def _check_proof_data_policy(contract: dict) -> list[str]:
    problems: list[str] = []
    policy = contract.get("proof_data_policy")
    if not isinstance(policy, dict) or not policy:
        return ["host_artifact_contract: proof_data_policy must be a non-empty object"]
    requirement = policy.get("requirement")
    if not isinstance(requirement, str) or not requirement.strip():
        problems.append("host_artifact_contract: proof_data_policy.requirement required")
    roots = policy.get("approved_fixture_roots")
    if not isinstance(roots, list) or not roots:
        problems.append("host_artifact_contract: proof_data_policy.approved_fixture_roots must be non-empty")
    elif not all(isinstance(r, str) and r.strip() for r in roots):
        problems.append("host_artifact_contract: approved_fixture_roots entries must be non-empty strings")
    else:
        for root in roots:
            problems.extend(_missing([root.rstrip("/")], kind="proof fixture root"))
    return problems


def _check_gate_state(gate: dict) -> list[str]:
    problems: list[str] = []
    status = gate.get("status")
    if not isinstance(status, str) or not status.strip():
        problems.append("nf_removal_compatibility_gate.status missing or invalid (fail closed)")
        return problems
    normalized = status.strip().lower()
    if normalized == "blocked":
        if gate.get("tested_core_sha") or gate.get("tested_plugin_sha"):
            problems.append(
                "gate records tested SHAs but status is still blocked; remove shas or set status open "
                "with owner approval"
            )
    elif normalized == "open":
        for field in ("tested_core_sha", "tested_plugin_sha"):
            val = gate.get(field)
            if not _is_full_git_sha(val):
                problems.append(
                    f"nf_removal_compatibility_gate: status open requires a full 40-character "
                    f"lowercase hex git commit id for {field}"
                )
    else:
        problems.append(
            f"nf_removal_compatibility_gate.status {status!r} invalid; use blocked or open with evidence"
        )
    return problems


def _nf_host_paths_required(gate: dict) -> bool:
    """Fail closed: require NF host paths unless gate is explicitly open with both tested SHAs."""
    problems = _check_gate_state(gate)
    if problems:
        return True
    status = str(gate.get("status")).strip().lower()
    if status != "open":
        return True
    return not (
        _is_full_git_sha(gate.get("tested_core_sha")) and _is_full_git_sha(gate.get("tested_plugin_sha"))
    )


def _check_contract_qualifiers(contract: dict, *, require_host_ddl: bool) -> list[str]:
    problems: list[str] = []
    if contract.get("host_artifact_contract_version") != CONTRACT_VERSION:
        problems.append(
            f"host_artifact_contract: expected host_artifact_contract_version {CONTRACT_VERSION}"
        )

    raw = json.dumps(contract, ensure_ascii=True).lower()
    for token in FORBIDDEN_PROOF_TOKENS:
        if token in raw:
            problems.append(f"host_artifact_contract: forbidden token {token!r} in contract JSON")

    for section in (
        "proof_data_policy",
        "building_model_authority",
        "timescale_host_boundary",
        "nf_removal_compatibility_gate",
    ):
        if section not in contract:
            problems.append(f"host_artifact_contract: missing section {section}")

    gate = contract.get("nf_removal_compatibility_gate") or {}
    problems.extend(_record_tested_shas_on_valid(gate.get("record_tested_shas_on")))
    problems.extend(_check_proof_data_policy(contract))

    bma = contract.get("building_model_authority") or {}
    if not bma.get("authoritative") or not bma.get("identity_preservation"):
        problems.append("host_artifact_contract: building_model_authority incomplete")

    ts = contract.get("timescale_host_boundary") or {}
    portable = ts.get("portable_core_ddl")
    if portable:
        problems.extend(_missing([portable], kind="timescale boundary DDL"))
    if require_host_ddl:
        for rel in (ts.get("host_install_ddl"), ts.get("adapter_ddl")):
            if rel:
                problems.extend(_missing([rel], kind="timescale host boundary DDL"))
    hypertables = ts.get("hypertables") or []
    if not hypertables:
        problems.append("timescale_host_boundary: hypertables list empty")
    retention = ts.get("retention") or {}
    for key in ("scope_function", "enforce_function", "preview_function", "isolation_rule"):
        if key not in retention:
            problems.append(f"timescale_host_boundary.retention: missing {key}")
    atomic = ts.get("atomic_refresh_and_migration") or {}
    for key in ("install_transaction", "upgrade_guard", "rollback_on_failure"):
        if key not in atomic:
            problems.append(f"timescale_host_boundary.atomic_refresh_and_migration: missing {key}")

    return problems


def check(boundary: dict, contract: dict) -> list[str]:
    problems: list[str] = []
    if boundary.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"plans/minimal-core-boundary.json: expected schema_version {SCHEMA_VERSION}")

    gate = contract.get("nf_removal_compatibility_gate") or {}
    problems.extend(_check_gate_state(gate))
    require_host = _nf_host_paths_required(gate)
    problems.extend(_check_contract_qualifiers(contract, require_host_ddl=require_host))

    core = boundary.get("minimal_core") or {}
    problems.extend(_missing(core.get("required_directories") or [], kind="minimal_core directory"))
    problems.extend(_missing(core.get("required_files") or [], kind="minimal_core file"))
    for rel in core.get("build_scripts_remain_in_core") or []:
        problems.extend(_missing([rel], kind="core build script"))

    if _nf_host_paths_required(gate):
        host = boundary.get("nf_host_transitional") or {}
        problems.extend(_missing(host.get("required_directories") or [], kind="nf_host directory"))
        problems.extend(_missing(host.get("required_files") or [], kind="nf_host file"))

    for rel in (boundary.get("nf_host_transitional") or {}).get("workflows_moved_to_plugin") or []:
        if (ROOT / rel).exists():
            problems.append(f"{rel} belongs to normalframework/nf-open-fdd, not core")

    contract_path = (boundary.get("nf_host_transitional") or {}).get("removal_gate_contract_path")
    if contract_path and not (ROOT / contract_path).is_file():
        problems.append(f"removal gate contract missing: {contract_path}")

    return problems


def inventory(boundary: dict, contract: dict) -> dict:
    gate = contract.get("nf_removal_compatibility_gate") or {}
    host = boundary.get("nf_host_transitional") or {}
    ts = contract.get("timescale_host_boundary") or {}
    return {
        "gate_status": gate.get("status"),
        "contract_version": contract.get("host_artifact_contract_version"),
        "minimal_core_directories": len((boundary.get("minimal_core") or {}).get("required_directories") or []),
        "nf_host_directories": len(host.get("required_directories") or []),
        "nf_host_files": len(host.get("required_files") or []),
        "hypertable_count": len(ts.get("hypertables") or []),
        "artifact_kinds": sorted((contract.get("artifact_kinds") or {}).keys()),
        "migration_stages": (boundary.get("migration_stages") or {}).get("stage_ids"),
        "record_evidence_on": gate.get("record_tested_shas_on"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail when boundary or gate checks fail")
    parser.add_argument("--inventory", action="store_true", help="print JSON inventory and exit 0")
    args = parser.parse_args(argv)
    if not args.check and not args.inventory:
        args.check = True

    boundary = _load(BOUNDARY, "boundary manifest")
    contract = _load(CONTRACT, "host artifact contract")

    if args.inventory:
        print(json.dumps(inventory(boundary, contract), indent=2, sort_keys=True))
        return 0

    problems = check(boundary, contract)
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print(
            f"\n{len(problems)} problem(s). NF removal stays blocked until #2073 and #2119; see "
            "plans/nf-plugin-compatibility-gate.md",
            file=sys.stderr,
        )
        return 1
    print("minimal-core boundary and NF removal gate: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
