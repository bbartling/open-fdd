#!/usr/bin/env python3
"""Export the generic integration reference bundle (open_fdd/data/integration_reference/).

The bundle is 100% synthetic: ``generate(0, 2, 1, profile=\"basic\")`` written to disk. ``points.json`` and
``samples.json`` are the bind layer (``Dataset.to_core_rows``); ``canonical.json`` is the scratch-ready dataset;
``golden.json`` holds pandas oracle rows for a small directed rule set.

    python3 scripts/nf/export_integration_reference.py
    python3 scripts/nf/export_integration_reference.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "open_fdd" / "data" / "integration_reference"

BUNDLE_VERSION = 1
SITE_ID = "ref-site"
SEED, EQUIPS, DAYS, PROFILE = 0, 2, 1, "basic"
GOLDEN_RULES = ("FC1", "ECON-1", "MECH-OAT-1", "HW-OAT-1")


def _write(path: Path, obj: object) -> bytes:
    text = json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    path.write_text(text, encoding="utf-8")
    return text.encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_bundle() -> dict[str, object]:
    sys.path.insert(0, str(ROOT))
    from open_fdd.parity import GENERATOR_VERSION, generate, reference  # noqa: WPS433

    ds = generate(SEED, EQUIPS, DAYS, PROFILE)
    points, samples = ds.to_core_rows(SITE_ID)
    columnar: dict[str, dict] = {}
    for site_id, point_key, ts_ms, value in samples:
        block = columnar.setdefault(point_key, {"site_id": site_id, "ts_ms": [], "value": []})
        block["ts_ms"].append(ts_ms)
        block["value"].append(value)
    golden = reference(ds, list(GOLDEN_RULES))
    manifest = {
        "bundle_version": BUNDLE_VERSION,
        "generator_version": GENERATOR_VERSION,
        "site_id": SITE_ID,
        "seed": SEED,
        "equips": EQUIPS,
        "days": DAYS,
        "profile": PROFILE,
        "content_hash": ds.content_hash(),
        "golden_rules": list(GOLDEN_RULES),
        "input_contract_version": 3,
    }
    return {
        "manifest.json": manifest,
        "canonical.json": ds.canonical(),
        "points.json": {"site_id": SITE_ID, "points": points},
        "samples.json": {"site_id": SITE_ID, "encoding": "columnar_by_point_key", "series": columnar},
        "golden.json": {"rules": golden},
    }


def write_bundle(files: dict[str, object]) -> dict[str, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    hashes = {name: _sha(_write(OUT / name, obj)) for name, obj in files.items()}
    _write(OUT / "hashes.json", {"files": hashes})
    return hashes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail when committed bundle bytes are stale")
    args = ap.parse_args()
    fresh_files = build_bundle()
    fresh_hashes = {name: _sha(json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=True).encode() + b"\n")
                    for name, obj in fresh_files.items()}
    if args.check:
        if not (OUT / "hashes.json").is_file():
            print("integration reference bundle missing; run export_integration_reference.py", file=sys.stderr)
            return 1
        committed = json.loads((OUT / "hashes.json").read_text(encoding="utf-8"))["files"]
        stale = [name for name, digest in fresh_hashes.items() if committed.get(name) != digest]
        if stale:
            print("integration reference bundle is stale: " + ", ".join(stale), file=sys.stderr)
            return 1
        print("integration reference bundle is up to date")
        return 0
    write_bundle(fresh_files)
    print(f"wrote integration reference bundle under {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
