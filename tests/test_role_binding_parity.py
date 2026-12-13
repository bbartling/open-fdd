"""JS bindRoles and Python bind_roles read one AHU/VAV fixture (tests/fixtures/ahu_vav_role_binding.json)."""
from __future__ import annotations

import json
from pathlib import Path

from open_fdd.binding.model import Point, bind_roles
from open_fdd.plot_spec import _bind_roles

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/ahu_vav_role_binding.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "sql/fdd/generated/fdd-catalog.json").read_text(encoding="utf-8"))

PAIRS = (
    ("discharge_air_temperature", "terminal_unit_discharge_air_temperature"),
    ("heating_valve_position_command", "terminal_unit_heating_valve_position_command"),
)


def _equip(row: dict) -> dict:
    return {"name": row["id"], "attrs": {"id": row["id"], "markers": row["markers"], "siteRef": FIXTURE["site"]}}


def _points(row: dict) -> list[Point]:
    return [
        Point(p["id"], p["id"], p["id"], list(p["markers"]), "", "Number", row["id"], FIXTURE["site"], "", "", p["cls"], None)
        for p in row["points"]
    ]


def _bound_ids(bound: dict) -> dict[str, list[str]]:
    return {role: [p.uuid for p in bound[role]] for role in FIXTURE["roles"]}


def test_python_binders_match_the_shared_ahu_vav_fixture():
    assert CATALOG["equip_marker_implies"]["vav"] == ["airTerminalUnit"]
    for row in FIXTURE["equipment"]:
        equip = _equip(row)
        points = _points(row)
        got = _bound_ids(bind_roles(FIXTURE["roles"], points, CATALOG, equip))
        assert got == row["expect"], row["id"]
        spec_points = [
            {"uuid": p["id"], "name": p["id"], "tags": list(p["markers"]), "cls": p["cls"]}
            for p in row["points"]
        ]
        spec = _bind_roles(FIXTURE["roles"], spec_points, CATALOG, equip)
        assert {role: [p["uuid"] for p in spec[role]] for role in FIXTURE["roles"]} == row["expect"]
        for left, right in PAIRS:
            assert not (set(got[left]) & set(got[right])), row["id"]
