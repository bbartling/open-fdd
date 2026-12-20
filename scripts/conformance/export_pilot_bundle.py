#!/usr/bin/env python3
"""Build the engine-neutral 5.2.0 pilot conformance bundle (open_fdd/data/conformance_bundle/pilot/).

100% synthetic data: ``generate(0, 4, 2, profile=\"inject\")``. Engineering answers are the DuckDB SQL pack at
export time, cross-checked against the pandas oracle for the pilot computation ids. No site or customer names.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "open_fdd" / "data" / "conformance_bundle" / "pilot"

BUNDLE_VERSION = 2
SUITE = "pilot"
SITE_ID = "conf-generic-site-alpha"
SEED, EQUIPS, DAYS, PROFILE = 0, 4, 2, "inject"
PILOT_RULES = ("FC1", "FC3", "VAV-1", "SV-RANGE", "AVG-ZONE-TEMP", "SV-STALE")
OPEN_FDD_BASELINE_SHA = "935be5c6be0d6ab06a364cd3c502edb1600c7a8e"

PAYLOAD_FILES = (
    "manifest.json",
    "reference_dataset/canonical.json",
    "engineering_oracle_v1/rules.json",
    "consumer_integration_v1/index.json",
    "rdf_reference/generic-site.ttl",
)


def serialize_payload(obj: object) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, obj: object) -> bytes:
    data = serialize_payload(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def _row_key(row: dict) -> tuple:
    return (
        row.get("equipment_id", ""),
        row.get("series_id", ""),
        row.get("sensor_role", ""),
    )


def _normalize_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=_row_key)


def build_bundle() -> dict[str, object]:
    sys.path.insert(0, str(ROOT))
    from open_fdd.parity import GENERATOR_VERSION, compare, generate, reference, run_adapter, Policy
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    ds = generate(SEED, EQUIPS, DAYS, PROFILE)
    oracle_rows = run_adapter(DuckDBAdapter(), ds, PILOT_RULES)
    ref = reference(ds, list(PILOT_RULES))
    verdict = compare(oracle_rows, ref, Policy.default(stress=False, require_all_twins=False))
    if not verdict.ok:
        raise SystemExit(f"pandas cross-check failed at export: {verdict.summary()}")

    manifest = {
        "bundle_version": BUNDLE_VERSION,
        "suite": SUITE,
        "site_id": SITE_ID,
        "generator_version": GENERATOR_VERSION,
        "dataset": {
            "seed": SEED,
            "equips": EQUIPS,
            "days": DAYS,
            "profile": PROFILE,
            "content_hash": ds.content_hash(),
        },
        "pilot_computations": list(PILOT_RULES),
        "engineering_oracle_authority": "engineering_oracle_v1",
        "engineering_oracle_baseline": "duckdb_sql_pack",
        "open_fdd_baseline_sha": OPEN_FDD_BASELINE_SHA,
        "consumer_integration_authority": "consumer_integration_v1",
        "rdf_reference": "rdf_reference/generic-site.ttl",
        "executable_without_nf": True,
        "negative_control": {
            "rule_id": "FC1",
            "equipment_id": "AHU-2",
            "field": "fault_hours",
            "wrong_value": -1.0,
            "note": "Validator must reject this deliberate oracle corruption in tests.",
        },
    }
    oracle_doc = {
        "authority": "engineering_oracle_v1",
        "baseline": "duckdb_sql_pack",
        "pilot_computations": list(PILOT_RULES),
        "rules": {rid: _normalize_rows(oracle_rows[rid]) for rid in PILOT_RULES},
    }
    consumer_index = json.loads((OUT / "consumer_integration_v1" / "index.json").read_text(encoding="utf-8"))
    rdf_ttl = (OUT / "rdf_reference" / "generic-site.ttl").read_bytes()
    return {
        "manifest.json": manifest,
        "reference_dataset/canonical.json": ds.canonical(),
        "engineering_oracle_v1/rules.json": oracle_doc,
        "consumer_integration_v1/index.json": consumer_index,
        "rdf_reference/generic-site.ttl": rdf_ttl.decode("utf-8"),
    }


def write_bundle(files: dict[str, object], out: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for name in PAYLOAD_FILES:
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith(".ttl"):
            payload = files[name].encode("utf-8") if isinstance(files[name], str) else files[name]
            path.write_bytes(payload)
            hashes[name] = _sha(payload)
        else:
            hashes[name] = _sha(_write(path, files[name]))
    _write(out / "hashes.json", {"files": hashes})
    return hashes


def verify_bundle_integrity(bundle_dir: Path) -> list[str]:
    hashes_path = bundle_dir / "hashes.json"
    if not hashes_path.is_file():
        return ["missing hashes.json"]
    committed = json.loads(hashes_path.read_text(encoding="utf-8"))["files"]
    stale: list[str] = []
    for name, digest in committed.items():
        path = bundle_dir / name
        if not path.is_file():
            stale.append(f"missing {name}")
            continue
        if _sha(path.read_bytes()) != digest:
            stale.append(f"hash mismatch {name}")
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify on-disk bytes match hashes.json")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    if args.check:
        stale = verify_bundle_integrity(args.out)
        if stale:
            print("conformance pilot bundle:", ", ".join(stale), file=sys.stderr)
            return 1
        print("conformance pilot bundle: OK")
        return 0
    files = build_bundle()
    hashes = write_bundle(files, args.out)
    print(f"wrote {args.out} ({len(hashes)} payload files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
