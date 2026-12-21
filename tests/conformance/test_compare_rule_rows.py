"""Unit tests for conformance row comparison (#2140 Codex review)."""
from __future__ import annotations

from pathlib import Path

from open_fdd.conformance.bundle import BUNDLE_DIR, verify_integrity
from open_fdd.conformance.rows import compare_rule_rows

_E = ("E", "", "")


def test_conflicting_engine_duplicates_not_silent():
    oracle = [{"equipment_id": "E", "fault_hours": 1.0}]
    engine = [
        {"equipment_id": "E", "fault_hours": 111.0},
        {"equipment_id": "E", "fault_hours": 1.0},
    ]
    probs = compare_rule_rows(engine, oracle)
    assert probs, "conflicting duplicate engine rows must fail"
    assert any("conflicting" in p for p in probs)


def test_multiplicity_engine_two_oracle_one():
    oracle = [{"equipment_id": "E", "fault_hours": 1.0}]
    engine = [
        {"equipment_id": "E", "fault_hours": 1.0},
        {"equipment_id": "E", "fault_hours": 1.0},
    ]
    probs = compare_rule_rows(engine, oracle)
    assert probs
    assert any("duplicate identity" in p or "multiplicity" in p for p in probs)


def test_identical_duplicates_either_order_fail():
    row = {"equipment_id": "E", "fault_hours": 1.0}
    oracle = [row, row]
    engine = [{"equipment_id": "E", "fault_hours": 1.0}]
    assert compare_rule_rows(engine, oracle)
    assert compare_rule_rows(oracle, engine)


def test_omitted_column_vs_explicit_null():
    oracle = [{"equipment_id": "E", "fault_hours": 1.0, "covered_hours": None}]
    engine = [{"equipment_id": "E", "fault_hours": 1.0}]
    probs = compare_rule_rows(engine, oracle)
    assert any("covered_hours" in p and "omitted vs present" in p for p in probs)


def test_required_equipment_id_omitted():
    probs = compare_rule_rows([{"fault_hours": 1.0}], [{"equipment_id": "E", "fault_hours": 1.0}])
    assert any("equipment_id" in p for p in probs)


def test_matching_single_rows_still_ok():
    row = {"equipment_id": "E", "fault_hours": 1.0, "covered_hours": None}
    assert compare_rule_rows([row], [dict(row)]) == []


def test_extra_rows_with_null_series_id_sorts_without_typeerror():
    engine = [
        {"equipment_id": "E", "series_id": None, "fault_hours": 1.0},
        {"equipment_id": "E", "series_id": "A", "fault_hours": 2.0},
    ]
    probs = compare_rule_rows(engine, [])
    assert probs
    assert any("unexpected rows" in p for p in probs)


def test_bool_fault_hours_not_equal_to_float():
    oracle = [{"equipment_id": "E", "fault_hours": 1.0}]
    engine = [{"equipment_id": "E", "fault_hours": True}]
    probs = compare_rule_rows(engine, oracle)
    assert any("fault_hours" in p and "type mismatch" in p for p in probs)


def test_huge_numeric_overflow_returns_mismatch():
    oracle = [{"equipment_id": "E", "fault_hours": 1.0}]
    engine = [{"equipment_id": "E", "fault_hours": 10**400}]
    probs = compare_rule_rows(engine, oracle)
    assert any("fault_hours" in p for p in probs)


def test_string_fault_hours_mismatch_not_valueerror():
    oracle = [{"equipment_id": "E", "fault_hours": 1.0}]
    for bad in ("bad", True):
        engine = [{"equipment_id": "E", "fault_hours": bad}]
        probs = compare_rule_rows(engine, oracle)
        assert probs
        assert any("fault_hours" in p for p in probs)


def test_bundle_integrity_rejects_crlf_bytes(tmp_path):
    """Strict byte hashes must fail when CRLF is introduced (Windows-style checkout)."""
    import shutil

    dest = tmp_path / "pilot"
    shutil.copytree(BUNDLE_DIR, dest)
    assert verify_integrity(dest) == []
    manifest = dest / "manifest.json"
    manifest.write_bytes(manifest.read_bytes().replace(b"\n", b"\r\n"))
    assert verify_integrity(dest) != []


def test_gitattributes_pins_conformance_bundle_lf():
    attrs = (Path(__file__).resolve().parents[2] / ".gitattributes").read_text(encoding="utf-8")
    assert "open_fdd/data/conformance_bundle/** text eol=lf" in attrs
