"""#1969: healthy basic (and sick on basic) do not drive both AHU valves open outside inject faults."""
from __future__ import annotations

import pytest

from open_fdd.parity import generate


def _both_open(rows, thresh: float = 5.0) -> int:
    n = 0
    for r in rows:
        clg = r.get("cooling_valve_position_command") or 0
        htg = r.get("heating_valve_position_command") or 0
        if clg > thresh and htg > thresh:
            n += 1
    return n


@pytest.mark.parametrize("profile", ["basic", "edge"])
def test_ahu_valves_mutually_exclusive(profile: str):
    ds = generate(0, 4, 3, profile)
    by_equip: dict[str, list] = {}
    for row in ds.history:
        eid = row["equipment_id"]
        if not eid.startswith("AHU-"):
            continue
        by_equip.setdefault(eid, []).append(row)
    for eid, rows in sorted(by_equip.items()):
        assert _both_open(rows) == 0, f"{eid} {profile}: both valves >5%"
