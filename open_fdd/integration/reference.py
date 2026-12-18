"""Generic integration reference bundle: synthetic bind layer + scratch dataset + golden rule rows."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from open_fdd.parity.dataset import Dataset

BUNDLE_DIR = Path(__file__).resolve().parent.parent / "data" / "integration_reference"


def _read(name: str) -> Any:
    return json.loads((BUNDLE_DIR / name).read_text(encoding="utf-8"))


def manifest() -> dict:
    """Bundle metadata (seed, generator version, directed golden rules)."""
    return _read("manifest.json")


def bind_layer() -> tuple[list[dict], list[tuple[str, str, int, float]]]:
    """Point metadata and long SI samples before wide ``history`` (``fdd.point`` + ``fdd.input_sample`` shape)."""
    points = _read("points.json")["points"]
    payload = _read("samples.json")
    series = payload["series"]
    out: list[tuple[str, str, int, float]] = []
    for point_key, block in series.items():
        site_id = block["site_id"]
        for ts_ms, value in zip(block["ts_ms"], block["value"]):
            out.append((site_id, point_key, ts_ms, value))
    out.sort(key=lambda r: (r[1], r[2]))
    return points, out


def dataset_from_canonical(data: dict) -> Dataset:
    """Rebuild a :class:`~open_fdd.parity.dataset.Dataset` from ``canonical.json``."""
    kwargs = {k: data[k] for k in (
        "seed", "equips", "days", "profile", "step_seconds", "history_columns", "history", "weather",
        "authorized_series", "series", "equipment", "utility_monthly", "utility_interval", "model", "role_map",
        "faults", "meta")}
    kwargs["units"] = data.get("units") or {a["role"]: a["unit"] for a in data["authorized_series"]}
    if data.get("sweep_series"):
        kwargs["sweep_series"] = data["sweep_series"]
    return Dataset(**kwargs)


def load_reference_dataset() -> Dataset:
    """Scratch-ready dataset shipped with the wheel (synthetic two-AHU, one-day ``basic`` profile)."""
    return dataset_from_canonical(_read("canonical.json"))


def golden_rules() -> dict:
    """Pandas oracle rows for the directed rule ids listed in ``manifest.json``."""
    return _read("golden.json")["rules"]
