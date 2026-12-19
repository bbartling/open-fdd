"""Full-inventory tests for scripts/check_authored_sql_lines.py (--inventory)."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_authored_sql_lines.py"


def _load_mod():
    spec = importlib.util.spec_from_file_location("check_authored_sql_lines", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_authored_sql_lines"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def cas():
    return _load_mod()


def test_inventory_check_passes_on_repo_tree(cas):
    manifest = json.loads((ROOT / "sql/authored_sql_manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == 2
    assert manifest["computations_total"] == 114
    errors: list[str] = []
    cas._check_inventory(errors)
    assert errors == [], errors


def test_pending_line_ceiling_enforced(cas, tmp_path, monkeypatch):
    rules = tmp_path / "rules"
    rules.mkdir()
    lines = [f"-- line {i}\n" for i in range(22)]
    lines.append("WITH x AS (SELECT 1 AS raw_fault FROM history)\n")
    lines.append("SELECT * FROM x;\n")
    (rules / "bad.sql").write_text("".join(lines), encoding="utf-8")
    reg = tmp_path / "registry.yaml"
    reg.write_text("rules:\n- rule_id: BAD-1\n  sql_file: bad.sql\n", encoding="utf-8")
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "fdd": {"pending_lines": {"BAD-1": 22}, "pending_structure": []},
                "analytics": {"pending_lines": {}, "pending_structure": []},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "RULES_DIR", rules)
    monkeypatch.setattr(cas, "REGISTRY", reg)
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "AUTHORED_JSON", tmp_path / "missing.json")
    monkeypatch.setattr(cas, "ANALYTICS_DIR", tmp_path / "empty_analytics")
    (tmp_path / "empty_analytics").mkdir()
    monkeypatch.setattr(cas, "_load_analytics", lambda: {})
    monkeypatch.setattr(cas, "_load_registry", lambda: {"BAD-1": "bad.sql"})
    errors: list[str] = []
    cas._check_inventory(errors)
    assert any("exceeds grandfather ceiling" in e for e in errors)


def test_inflated_pending_ceiling_fails_even_below_cap(cas, tmp_path, monkeypatch):
    """Ceiling must equal live line count (Codex: 41 -> 141 in manifest with 41-line file)."""
    rules = tmp_path / "rules"
    rules.mkdir()
    lines = [f"-- line {i}\n" for i in range(15)]
    lines.append("WITH x AS (SELECT 1 AS raw_fault FROM history)\nSELECT * FROM x;\n")
    (rules / "bad.sql").write_text("".join(lines), encoding="utf-8")
    reg = tmp_path / "registry.yaml"
    reg.write_text("rules:\n- rule_id: BAD-1\n  sql_file: bad.sql\n", encoding="utf-8")
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "fdd": {"pending_lines": {"BAD-1": 141}, "pending_structure": {}},
                "analytics": {"pending_lines": {}, "pending_structure": {}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "RULES_DIR", rules)
    monkeypatch.setattr(cas, "REGISTRY", reg)
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "AUTHORED_JSON", tmp_path / "missing.json")
    monkeypatch.setattr(cas, "ANALYTICS_DIR", tmp_path / "empty_analytics")
    (tmp_path / "empty_analytics").mkdir()
    monkeypatch.setattr(cas, "_load_analytics", lambda: {})
    monkeypatch.setattr(cas, "_load_registry", lambda: {"BAD-1": "bad.sql"})
    monkeypatch.setattr(cas, "_manifest_base_ref", lambda: None)
    errors: list[str] = []
    cas._check_inventory(errors)
    assert any("must equal live authored lines" in e for e in errors), errors


def test_pending_lines_cannot_grandfather_below_minimum(cas, tmp_path, monkeypatch):
    """Codex: pending_lines=1 with a one-line file must fail (min 10 enforced)."""
    an_dir = tmp_path / "analytics"
    an_dir.mkdir()
    (an_dir / "motor_weekly_runtime.sql").write_text("SELECT 1;\n", encoding="utf-8")
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "compliant_count": 0,
                "compliant_lines_count": 0,
                "fdd": {"pending_lines": {}, "pending_structure": {}},
                "analytics": {
                    "pending_lines": {"motor_weekly_runtime": 1},
                    "pending_structure": {},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "ANALYTICS_DIR", an_dir)
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "AUTHORED_JSON", tmp_path / "missing.json")
    monkeypatch.setattr(cas, "RULES_DIR", tmp_path / "rules")
    (tmp_path / "rules").mkdir()
    monkeypatch.setattr(cas, "_load_registry", lambda: {})
    monkeypatch.setattr(cas, "_load_analytics", lambda: {"motor_weekly_runtime": "motor_weekly_runtime.sql"})
    monkeypatch.setattr(cas, "_manifest_base_ref", lambda: None)
    errors: list[str] = []
    cas._check_inventory(errors)
    assert any("below minimum" in e for e in errors), errors
    assert any("invalid" in e and "grandfather only" in e for e in errors), errors


def test_issue_citation_swap_not_grandfathered(cas):
    """Pinned violation text must match exactly (Codex Synth-59 -> Synth-99)."""
    baseline = {
        "X": [
            'rule.sql:1: dev/PR/test reference in authored SQL comment: -- Synth-59 AHU_CASE_FC1',
        ]
    }
    old = "-- Synth-59 AHU_CASE_FC1\nSELECT 1;\n"
    assert cas._structure_gate_errors("X", "rule.sql", old, baseline) == []
    swapped = "-- Synth-99 AHU_CASE_NEW\nSELECT 1;\n"
    errs = cas._structure_gate_errors("X", "rule.sql", swapped, baseline)
    assert errs and any("new structure violation" in e for e in errs), errs


def test_issue_ref_in_authored_comment(cas):
    errs = cas._structure_errors("rule.sql", "-- Follow #2107 for results\nSELECT 1;\n")
    assert errs and any("issue citation" in e and "#2107" in e for e in errs)


def test_fragment_release_branch_ref(cas):
    errs = cas._dev_reference_errors("foo.sql", "-- release/5.1.2\n")
    assert errs and "release/5.1.2" in errs[0]


def test_pilot_analytics_rejects_line_growth(cas, tmp_path, monkeypatch):
    """#2107 pilots stay in pending_lines until shrink; growth fails under --inventory."""
    an_dir = tmp_path / "analytics"
    an_dir.mkdir()
    base_lines = 149
    grown_lines = base_lines + 100
    (an_dir / "motor_weekly_runtime.sql").write_text(("-- pad\n" * grown_lines) + "SELECT 1;\n", encoding="utf-8")
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "compliant_count": 0,
                "compliant_lines_count": 0,
                "fdd": {"pending_lines": {}, "pending_structure": {}},
                "analytics": {
                    "pending_lines": {"motor_weekly_runtime": base_lines},
                    "pending_structure": {},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "ANALYTICS_DIR", an_dir)
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "AUTHORED_JSON", tmp_path / "missing.json")
    monkeypatch.setattr(cas, "RULES_DIR", tmp_path / "rules")
    (tmp_path / "rules").mkdir()
    monkeypatch.setattr(cas, "_load_registry", lambda: {})
    monkeypatch.setattr(cas, "_load_analytics", lambda: {"motor_weekly_runtime": "motor_weekly_runtime.sql"})
    monkeypatch.setattr(cas, "_manifest_base_ref", lambda: None)
    errors: list[str] = []
    cas._check_inventory(errors)
    assert any("motor_weekly_runtime" in e and "exceeds grandfather ceiling" in e for e in errors), errors


def test_synth_test_note_same_line_replacement(cas):
    """Synth-/AHU_CASE test notes use the same guard as audited fragments (Codex)."""
    path = ROOT / "sql/analytics/anomaly_series_coverage.sql"
    assert path.is_file()
    real = path.read_text(encoding="utf-8")
    swapped = re.sub(r"^--[^\n]*\n", "-- Synth-59 AHU_CASE_FC1\n", real, count=1)
    direct = cas._structure_errors(path.name, swapped)
    assert direct and any("dev/PR/test reference" in e for e in direct), direct
    gate = cas._structure_gate_errors(
        "anomaly_series_coverage", path.name, swapped, {"anomaly_series_coverage": []}
    )
    assert gate and any("new structure violation" in e for e in gate), gate


def test_structure_baseline_rejects_new_violation(cas):
    """Grandfathered structure allows only baselined violations, not new ones (Codex)."""
    pending = {"anomaly_series_coverage": []}
    clean = "-- metric\n" * 12 + "SELECT 1;\n"
    assert cas._structure_gate_errors("anomaly_series_coverage", "anomaly_series_coverage.sql", clean, pending) == []
    dirty = "-- ok\n" * 9 + "SELECT 1;\n"
    dirty = "-- PR #1234\n" + dirty
    errors = cas._structure_gate_errors(
        "anomaly_series_coverage", "anomaly_series_coverage.sql", dirty, pending
    )
    assert errors and any("dev/PR" in e for e in errors), errors
    path = ROOT / "sql/analytics/anomaly_series_coverage.sql"
    if path.is_file():
        real = path.read_text(encoding="utf-8")
        swapped = re.sub(r"^--[^\n]*\n", "-- PR #1234\n", real, count=1)
        gate = cas._structure_gate_errors(
            "anomaly_series_coverage", path.name, swapped, {"anomaly_series_coverage": []}
        )
        assert gate and any("dev/PR" in e for e in gate), gate


def test_inventory_manifest_ratchet_on_tampered_file(cas, tmp_path, monkeypatch):
    """Regression: _check_inventory must fail when manifest raises a ceiling (CI path)."""
    base = json.loads((ROOT / "sql/authored_sql_manifest.json").read_text(encoding="utf-8"))
    section = ""
    pending: dict = {}
    for sec in ("fdd", "analytics"):
        cand = base[sec]["pending_lines"]
        if cand:
            section, pending = sec, cand
            break
    if pending:
        key = next(iter(pending))
        ceiling = int(pending[key])
    else:
        section = "fdd"
        key = "SYNTH-RATCHET-RULE"
        ceiling = 55
        base = json.loads(json.dumps(base))
        base["fdd"].setdefault("pending_lines", {})[key] = ceiling
    head = json.loads(json.dumps(base))
    head[section]["pending_lines"][key] = ceiling + 100
    tampered = tmp_path / "authored_sql_manifest.json"
    tampered.write_text(json.dumps(head), encoding="utf-8")
    monkeypatch.setattr(cas, "MANIFEST", tampered)
    monkeypatch.setattr(cas, "_manifest_base_ref", lambda: "base-ref")
    monkeypatch.setattr(cas, "_load_manifest_json_at_ref", lambda _ref: base)
    errors: list[str] = []
    cas._check_inventory(errors)
    assert any("manifest ratchet: raised pending_lines ceiling" in e for e in errors), errors


def test_inventory_manifest_ratchet_passes_with_zero_pending(cas, tmp_path, monkeypatch):
    """When base and head have no pending_lines, CI ratchet must not false-fail."""
    empty = {
        "version": 2,
        "fdd": {"pending_lines": {}, "pending_structure": {}},
        "analytics": {"pending_lines": {}, "pending_structure": {}},
    }
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(json.dumps(empty), encoding="utf-8")
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "_manifest_base_ref", lambda: "base-ref")
    monkeypatch.setattr(cas, "_load_manifest_json_at_ref", lambda _ref: json.loads(json.dumps(empty)))
    errors: list[str] = []
    cas._validate_manifest_ratchet_ci(errors, empty, {}, {})
    assert errors == []


def test_manifest_ratchet_fails_when_base_unreadable(cas, tmp_path, monkeypatch):
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "fdd": {"pending_lines": {}, "pending_structure": {}},
                "analytics": {"pending_lines": {}, "pending_structure": {}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setenv("OPENFDD_MANIFEST_BASE_REF", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
    monkeypatch.setattr(cas, "_load_manifest_json_at_ref", lambda _ref: None)
    errors: list[str] = []
    cas._validate_manifest_ratchet_ci(errors, cas._load_manifest(), {}, {})
    assert any("manifest ratchet: cannot resolve base ref" in e for e in errors), errors


def test_manifest_ratchet_skips_missing_manifest_at_base(cas, tmp_path, monkeypatch):
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "fdd": {"pending_lines": {}, "pending_structure": {}},
                "analytics": {"pending_lines": {"x": 99}, "pending_structure": {}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setenv("OPENFDD_MANIFEST_BASE_REF", "basebootstrap")
    monkeypatch.setattr(cas, "_load_manifest_json_at_ref", lambda _ref: "missing")
    errors: list[str] = []
    cas._validate_manifest_ratchet_ci(errors, cas._load_manifest(), {}, {})
    assert errors == []


def test_fdd_fragment_with_ordinary_name_audited(cas, tmp_path):
    frag = tmp_path / "foo.sql"
    frag.write_text("SELECT 1 AS x WHERE 1=1 -- PR #2106\n", encoding="utf-8")
    errs = cas._dev_reference_errors(frag.name, frag.read_text(encoding="utf-8"))
    assert errs and "PR #2106" in errs[0]


def test_semicolon_with_trailing_inline_comment_allowed(cas):
    sql = "SELECT 1 AS x LIMIT 10; -- cap rows\n"
    assert cas._structure_errors("t.sql", sql) == []


def test_quoted_dash_dash_not_treated_as_comment(cas):
    sql = "SELECT '--', CASE WHEN TRUE THEN 1 END, CASE WHEN TRUE THEN 2 END;\n"
    errs = cas._structure_errors("t.sql", sql)
    assert any("multiple CASE" in e for e in errs), errs


def test_quoted_dash_dash_does_not_hide_second_statement(cas):
    sql = "SELECT '--'; SELECT 2;\n"
    errs = cas._structure_errors("t.sql", sql)
    assert any("multiple statements" in e for e in errs), errs


def test_manifest_ratchet_rejects_raised_ceiling(cas, tmp_path, monkeypatch):
    mf_path = tmp_path / "authored_sql_manifest.json"
    base_mf = {
        "version": 2,
        "fdd": {"pending_lines": {}, "pending_structure": {}},
        "analytics": {"pending_lines": {"anomaly_series_coverage": 41}, "pending_structure": {}},
    }
    head_mf = {
        "version": 2,
        "fdd": {"pending_lines": {}, "pending_structure": {}},
        "analytics": {"pending_lines": {"anomaly_series_coverage": 141}, "pending_structure": {}},
    }
    mf_path.write_text(json.dumps(head_mf), encoding="utf-8")
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "_manifest_base_ref", lambda: "basedeadbeef")
    monkeypatch.setattr(cas, "_load_manifest_json_at_ref", lambda _ref: base_mf)
    errors: list[str] = []
    cas._validate_manifest_ratchet_ci(errors, cas._load_manifest(), {}, {})
    assert any("raised pending_lines ceiling" in e for e in errors), errors


def test_manifest_counts_match_live_tree(cas):
    mf = json.loads((ROOT / "sql/authored_sql_manifest.json").read_text(encoding="utf-8"))
    fdd_r, an_r = cas._inventory_resolve_maps()
    fdd_sec = cas._section(mf, "fdd", fdd_r)
    an_sec = cas._section(mf, "analytics", an_r)
    live = cas._compute_live_counts(
        fdd_sec["pending_lines"],
        an_sec["pending_lines"],
        fdd_sec["pending_structure"],
        an_sec["pending_structure"],
    )
    assert mf["compliant_count"] == live["lines_and_structure"]
    assert mf["compliant_lines_count"] == live["lines_in_band"]


def test_write_manifest_refuses_expanded_structure_baseline(cas, tmp_path, monkeypatch):
    fdd_resolve = {"X": ("x.sql", tmp_path / "x.sql")}
    (tmp_path / "x.sql").write_text("-- ok\nSELECT 1;\n", encoding="utf-8")
    old = {
        "version": 2,
        "fdd": {"pending_lines": {}, "pending_structure": {"X": ["x.sql:1: old violation"]}},
        "analytics": {"pending_lines": {}, "pending_structure": {}},
    }
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(json.dumps(old), encoding="utf-8")
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "RULES_DIR", tmp_path)
    monkeypatch.setattr(cas, "REGISTRY", tmp_path / "registry.yaml")
    (tmp_path / "registry.yaml").write_text("rules:\n- rule_id: X\n  sql_file: x.sql\n", encoding="utf-8")
    monkeypatch.setattr(cas, "ANALYTICS_DIR", tmp_path / "an")
    (tmp_path / "an").mkdir()
    monkeypatch.setattr(cas, "_load_registry", lambda: {"X": "x.sql"})
    monkeypatch.setattr(cas, "_load_analytics", lambda: {})
    with pytest.raises(SystemExit, match="expanded pending_structure"):
        cas._assert_manifest_ratchet(
            old,
            {},
            {},
            {"X": ["x.sql:1: old violation", "x.sql:2: new violation"]},
            {},
            force=False,
        )


def test_write_manifest_refuses_new_grandfather(cas, tmp_path, monkeypatch):
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    (rules_dir / "new_rule.sql").write_text("-- pad\n" * 25 + "SELECT 1;\n", encoding="utf-8")
    an_dir = tmp_path / "analytics"
    an_dir.mkdir()
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "fdd": {"pending_lines": {"OLD": 30}, "pending_structure": {}},
                "analytics": {"pending_lines": {}, "pending_structure": {}},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "RULES_DIR", rules_dir)
    monkeypatch.setattr(cas, "ANALYTICS_DIR", an_dir)
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "_load_registry", lambda: {"NEW-RULE": "new_rule.sql"})
    monkeypatch.setattr(cas, "_load_analytics", lambda: {})
    with pytest.raises(SystemExit, match="refusing new pending_lines"):
        cas._write_manifest(force=False)


def test_analytics_pending_ceiling(cas, tmp_path, monkeypatch):
    an_dir = tmp_path / "analytics"
    an_dir.mkdir()
    (an_dir / "long.sql").write_text("-- pad\n" * 25 + "SELECT 1;\n", encoding="utf-8")
    mf_path = tmp_path / "authored_sql_manifest.json"
    mf_path.write_text(
        json.dumps(
            {
                "version": 2,
                "fdd": {"pending_lines": {}, "pending_structure": []},
                "analytics": {"pending_lines": {"long_metric": 25}, "pending_structure": []},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cas, "ANALYTICS_DIR", an_dir)
    monkeypatch.setattr(cas, "MANIFEST", mf_path)
    monkeypatch.setattr(cas, "AUTHORED_JSON", tmp_path / "missing.json")
    monkeypatch.setattr(cas, "RULES_DIR", tmp_path / "rules")
    (tmp_path / "rules").mkdir()
    monkeypatch.setattr(cas, "_load_registry", lambda: {})
    monkeypatch.setattr(cas, "_load_analytics", lambda: {"long_metric": "long.sql"})
    errors: list[str] = []
    cas._check_inventory(errors)
    assert any("long_metric" in e and "exceeds grandfather ceiling" in e for e in errors)
