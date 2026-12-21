"""Load the shipped conformance pilot bundle and verify payload hashes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from open_fdd.integration.reference import dataset_from_canonical
from open_fdd.parity.dataset import Dataset

BUNDLE_DIR = Path(__file__).resolve().parent.parent / "data" / "conformance_bundle" / "pilot"

HASHED_PAYLOAD_FILES = (
    "manifest.json",
    "reference_dataset/canonical.json",
    "engineering_oracle_v1/rules.json",
    "consumer_integration_v1/index.json",
    "rdf_reference/generic-site.ttl",
)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_manifest(bundle_dir: Path | None = None) -> dict:
    root = bundle_dir or BUNDLE_DIR
    return _read_json(root / "manifest.json")


def load_oracle(bundle_dir: Path | None = None) -> dict:
    root = bundle_dir or BUNDLE_DIR
    return _read_json(root / "engineering_oracle_v1" / "rules.json")


def load_reference_dataset(bundle_dir: Path | None = None) -> Dataset:
    root = bundle_dir or BUNDLE_DIR
    canonical = _read_json(root / "reference_dataset" / "canonical.json")
    manifest = load_manifest(root)
    expected = manifest["dataset"]["content_hash"]
    ds = dataset_from_canonical(canonical)
    if ds.content_hash() != expected:
        raise ValueError(f"reference dataset content_hash {ds.content_hash()} != manifest {expected}")
    return ds


def verify_integrity(bundle_dir: Path | None = None) -> list[str]:
    root = bundle_dir or BUNDLE_DIR
    hashes_path = root / "hashes.json"
    if not hashes_path.is_file():
        return ["missing hashes.json"]
    committed = _read_json(hashes_path)["files"]
    stale: list[str] = []
    for name in HASHED_PAYLOAD_FILES:
        if name not in committed:
            stale.append(f"hashes.json missing entry for {name}")
    for name, digest in committed.items():
        path = root / name
        if not path.is_file():
            stale.append(f"missing {name}")
            continue
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != digest:
            stale.append(f"hash mismatch {name}")
    return stale
