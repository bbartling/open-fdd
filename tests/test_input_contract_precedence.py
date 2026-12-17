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
    assert "%" not in tokens["fraction"]
    assert "%" in tokens["PERCENT"]
    assert "pa" in tokens["PA"]
    assert "Pa" in tokens["PA"]
    assert "pascal" in tokens["PA"]
    assert "L/s" in tokens["L-PER-SEC"]
    assert "l-per-sec" in tokens["L-PER-SEC"]


def test_wire_unit_tokens_exclude_non_si_conversion_aliases():
    """Scratch wire is SI; °F and W must not be accepted tokens on DEG_C / KiloW (no rule-side conversion)."""
    tokens = _contract()["unit_tokens"]
    for bad in ("F", "degF", "°F", "fahrenheit", "K", "kelvin"):
        assert bad not in tokens["DEG_C"], bad
    for bad in ("W", "MW", "hp", "Btu/h", "ton"):
        assert bad not in tokens["KiloW"], bad
    for bad in ("Wh", "MWh", "kBtu", "therm"):
        assert bad not in tokens["KiloW-HR"], bad


def test_unit_tokens_match_sql_sensor_sweep_gates():
    """Long-form sensor_history.unit spellings must pass fdd.unit_declares_quantity (postgres_helpers)."""
    import sys

    sys.path.insert(0, str(ROOT / "scripts" / "nf"))
    from input_contract import _SCALE_SWEEP_QUANTITY, _sweep_accepts_unit

    tokens = _contract()["unit_tokens"]
    assert "degrees-celsius" not in tokens["DEG_C"]
    assert "kW" in tokens["KiloW"]
    for scale, quantity in _SCALE_SWEEP_QUANTITY.items():
        for spell in tokens[scale]:
            assert _sweep_accepts_unit(spell, quantity), (scale, spell, quantity)


def test_wire_si_spellings_imply_identity_not_mislabeled_values():
    """68 on a degF point is ~20 °C; listing degF as a DEG_C token would let 68 pass as °C without conversion."""
    tokens = _contract()["unit_tokens"]
    assert "degF" not in tokens["DEG_C"]
    assert "W" not in tokens["KiloW"]  # 1000 W must be stored as 1 kW before the KiloW wire, not as 1000
