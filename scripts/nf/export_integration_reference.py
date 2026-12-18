#!/usr/bin/env python3
"""Export the generic integration reference bundle (open_fdd/data/integration_reference/).

The bundle is 100% synthetic: ``generate(0, 2, 1, profile=\"basic\")`` written to disk. ``points.json`` and
``samples.json`` are the bind layer (``Dataset.to_core_rows`` plus site-level weather sidecar samples);
``canonical.json`` is the scratch-ready dataset;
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
WEATHER_EQUIP_ID = "site-weather"
WEATHER_ROLES = (
    "outdoor_air_intake_temperature",
    "weather_service_air_temperature",
    "weather_service_air_dew_point_temperature",
)


def _append_weather_bind(
    ds,
    site_id: str,
    points: list[dict],
    samples: list[tuple[str, str, int, float]],
) -> None:
    """Site weather sidecar (#2076): equipment history omit AHU-1 web columns; bind layer still carries site samples."""
    from open_fdd.parity.dataset import _load, _unit_for  # noqa: WPS433

    scales = _load("role_scales.json")["roles"]
    seen: set[str] = set()
    for row in ds.weather:
        ts_ms = row["ts"]
        for role in WEATHER_ROLES:
            value = row.get(role)
            if value is None:
                continue
            point_key = f"{WEATHER_EQUIP_ID}/{role}"
            if role not in seen:
                scale = scales.get(role)
                points.append({
                    "site_id": site_id,
                    "point_key": point_key,
                    "equipment_id": WEATHER_EQUIP_ID,
                    "role": role,
                    "kind": "numeric",
                    "unit": _unit_for(scale),
                    "si_unit": _unit_for(scale),
                    "scale": scale,
                    "binding_scope": "weather",
                })
                seen.add(role)
            samples.append((site_id, point_key, ts_ms, float(value)))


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
    _append_weather_bind(ds, SITE_ID, points, samples)
    samples.sort(key=lambda r: (r[1], r[2]))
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
        "weather_equipment_id": WEATHER_EQUIP_ID,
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
        stale: list[str] = []
        for name, digest in fresh_hashes.items():
            path = OUT / name
            if not path.is_file():
                stale.append(name)
                continue
            if _sha(path.read_bytes()) != digest:
                stale.append(name)
            elif committed.get(name) != digest:
                stale.append(f"{name} (hashes.json)")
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
