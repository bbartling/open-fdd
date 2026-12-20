#!/usr/bin/env python3
"""Minimal-core boundary and NF removal gate checks (#2073).

While host_artifact_contract.json reports nf_removal_compatibility_gate.status blocked,
this script requires every nf_host_transitional path in plans/minimal-core-boundary.json
to remain on disk. It does not delete or move NF trees; it prevents accidental early
removal before normalframework/nf-open-fdd records tested SHAs on #2119.

  python3 scripts/check_minimal_core_boundary.py --check
  python3 scripts/check_minimal_core_boundary.py --inventory
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOUNDARY = ROOT / "plans" / "minimal-core-boundary.json"
CONTRACT = ROOT / "open_fdd" / "data" / "host_artifact_contract.json"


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


def _gate_status(contract: dict) -> str:
    gate = contract.get("nf_removal_compatibility_gate") or {}
    return str(gate.get("status") or "blocked").lower()


def check(boundary: dict, contract: dict) -> list[str]:
    problems: list[str] = []
    if boundary.get("schema_version") != "1.0.0":
        problems.append("plans/minimal-core-boundary.json: unsupported schema_version")
    if contract.get("host_artifact_contract_version") != "1.0.0":
        problems.append("host_artifact_contract: unsupported host_artifact_contract_version")

    gate = contract.get("nf_removal_compatibility_gate") or {}
    if gate.get("status") != "blocked":
        problems.append(
            "nf_removal_compatibility_gate.status must stay blocked until #2119 records "
            "tested_core_sha and tested_plugin_sha; set shas in host_artifact_contract.json "
            "and flip status only with owner sign-off"
        )
    if gate.get("tested_core_sha") or gate.get("tested_plugin_sha"):
        if gate.get("status") == "blocked":
            problems.append(
                "gate records tested SHAs but status is still blocked; remove shas or open gate with owner approval"
            )

    core = boundary.get("minimal_core") or {}
    problems.extend(_missing(core.get("required_directories") or [], kind="minimal_core directory"))
    problems.extend(_missing(core.get("required_files") or [], kind="minimal_core file"))
    for rel in core.get("build_scripts_remain_in_core") or []:
        problems.extend(_missing([rel], kind="core build script"))

    if _gate_status(contract) == "blocked":
        host = boundary.get("nf_host_transitional") or {}
        problems.extend(_missing(host.get("required_directories") or [], kind="nf_host directory"))
        problems.extend(_missing(host.get("required_files") or [], kind="nf_host file"))
        problems.extend(_missing(host.get("required_workflows") or [], kind="nf_host workflow"))

    contract_path = (boundary.get("nf_host_transitional") or {}).get("removal_gate_contract_path")
    if contract_path and not (ROOT / contract_path).is_file():
        problems.append(f"removal gate contract missing: {contract_path}")

    return problems


def inventory(boundary: dict, contract: dict) -> dict:
    gate = contract.get("nf_removal_compatibility_gate") or {}
    host = boundary.get("nf_host_transitional") or {}
    return {
        "gate_status": gate.get("status"),
        "minimal_core_directories": len((boundary.get("minimal_core") or {}).get("required_directories") or []),
        "nf_host_directories": len(host.get("required_directories") or []),
        "nf_host_files": len(host.get("required_files") or []),
        "artifact_kinds": sorted((contract.get("artifact_kinds") or {}).keys()),
        "migration_stages": (boundary.get("migration_stages") or {}).get("stage_ids"),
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
            f"\n{len(problems)} problem(s). NF removal stays blocked until #2119; see "
            "plans/nf-plugin-compatibility-gate.md",
            file=sys.stderr,
        )
        return 1
    print("minimal-core boundary and NF removal gate: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
