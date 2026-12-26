"""A derived role is never bound from tags, and a role with custom markers binds only a point that carries them."""
from __future__ import annotations

import pytest

from open_fdd.binding.model import equip_parent_markers, load_catalog, score_point

CATALOG = load_catalog()
ROLES = CATALOG["roles"]
DERIVED = sorted(r for r, d in ROLES.items() if d.get("binding_scope") == "derived")
CUSTOM = sorted(r for r, d in ROLES.items() if d.get("binding_scope") != "derived" and d.get("custom_markers"))


def score(role: str, tags: list[str], cls: str = "") -> int:
    definition = ROLES[role]
    equip = {"attrs": {"markers": ",".join(["equip", *(definition.get("equip_markers") or [])])}}
    return score_point(tags=tags, cls=cls, weather=False, role=role, definition=definition,
                       parent=equip_parent_markers(equip, CATALOG))


def test_there_are_roles_to_check():
    assert len(DERIVED) >= 5 and CUSTOM


@pytest.mark.parametrize("role", DERIVED)
def test_derived_role_never_binds(role):
    assert score(role, [*(ROLES[role].get("markers") or []), *(ROLES[role].get("custom_markers") or [])]) == 0


@pytest.mark.parametrize("role", CUSTOM)
def test_custom_markers_are_required(role):
    tags = [*ROLES[role]["markers"], *ROLES[role]["custom_markers"]]
    assert score(role, tags) > 0
    for missing in ROLES[role]["custom_markers"]:
        assert score(role, [t for t in tags if t != missing]) == 0


def test_hot_water_pressure_sensor_is_not_a_reset_request_count():
    tags = ["point", "hot", "water", "delta", "pressure", "sensor", "his", "cur"]
    assert score("hot_water_reset_request_count", tags, "water-pressure-sensor") == 0
