"""The rule catalog's role bindings are the roles contract's haystack bindings (scripts/nf/build_rule_catalog.py)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "nf"))
from build_rule_catalog import BINDING_KEYS, UNBOUND_ROLES  # noqa: E402

CATALOG = json.loads((ROOT / "sql/fdd/generated/fdd-catalog.json").read_text(encoding="utf-8"))
CONTRACT = {r["role"]: r.get("haystack") or {}
            for r in json.loads((ROOT / "roles/openfdd-roles.json").read_text(encoding="utf-8"))["roles"]}


def test_every_catalog_binding_equals_the_roles_contract():
    for role, entry in CATALOG["roles"].items():
        expected = {k: v for k, v in CONTRACT[role].items() if k in BINDING_KEYS and not (k == "forbid" and not v)}
        got = {k: v for k, v in entry.items() if k in BINDING_KEYS}
        assert got == expected, role


def test_only_allow_listed_roles_are_unbound():
    explicit = {r for r, h in CONTRACT.items() if h.get("explicit_only")}  # bound only by ofddRole / SPARQL ?role (#1999)
    unbound = {r for r, e in CATALOG["roles"].items() if not (e.get("markers") or e.get("classes"))} - explicit
    assert unbound == set(UNBOUND_ROLES)


def test_supply_fan_status_is_not_bound_on_a_chiller():
    assert "chiller" in CATALOG["roles"]["supply_fan_operating_status"]["equip_forbid"]
