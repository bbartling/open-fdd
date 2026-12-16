"""Input contract: binding precedence text and unit tokens (#2076)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _contract() -> dict:
    return json.loads((ROOT / "sql/fdd/input_contract.json").read_text(encoding="utf-8"))


def test_binding_precedence_rules_are_documented():
    bp = _contract()["binding_precedence"]
    for key in ("own_before_site", "weather_sidecar", "zone_satisfied_fraction_scope"):
        assert key in bp and len(bp[key]) > 40, key
    text = " ".join(bp[k] for k in ("own_before_site", "weather_sidecar", "zone_satisfied_fraction_scope"))
    assert "qualifiedMaxCount" not in text.lower()
    assert "integrator" not in text.lower()


def test_every_role_scale_has_unit_tokens():
    import sys

    sys.path.insert(0, str(ROOT / "scripts" / "nf"))
    from input_contract import expected_unit_tokens

    contract = _contract()
    roles = contract["roles"]
    tokens = expected_unit_tokens()
    assert contract.get("unit_tokens") == tokens
    used = {spec["scale"] for spec in roles.values()}
    missing = sorted(used - set(tokens))
    assert missing == [], f"missing unit_tokens for scales: {missing}"


def test_unit_tokens_include_qudt_local_names_and_common_aliases():
    tokens = _contract()["unit_tokens"]
    assert "DEG_C" in tokens["DEG_C"]
    assert "degC" in tokens["DEG_C"]
    assert "°C" in tokens["DEG_C"]
    assert "PERCENT" in tokens["PERCENT"]
    assert "boolean" in tokens["boolean"]
