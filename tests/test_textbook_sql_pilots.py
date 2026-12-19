"""Textbook SQL contract: pilot templates, parity, and authored line limits."""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "textbook_pilot_expanded_lines.json"
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
sys.path.insert(0, str(ROOT / "sql" / "analytics"))
import render_analytics  # noqa: E402
import render_rule  # noqa: E402

# #2116 misc/util slice (expanded SQL pinned in textbook_pilot_slice_2116.json).
MISC_UTIL_RULES = (
    "cw_apr_1.sql",
    "cw_fan_1.sql",
    "cw_opt_1.sql",
    "hp1_discharge_cold.sql",
    "hw_oat_1.sql",
    "oat_meteo_fault.sql",
    "reset1_sat_oa_reset.sql",
    "sched1_unoccupied_runtime.sql",
    "sched247_always_on.sql",
    "sched_motor_offhrs.sql",
    "short_cycle.sql",
    "util_interval_fault.sql",
    "util_monthly_fault.sql",
    "wx1_oa_spike.sql",
)
PILOT_RULES = (
    "econ1_stuck_closed.sql",
    "fc7_sat_low_heating.sql",
    "chw1_low_dt.sql",
    "fan_runtime_hours.sql",
    "fault_elapsed_hours.sql",
    "pid_hunt_1.sql",
    "vlv1_clg_valve_leak.sql",
    "xs_clip.sql",
    "xs_copy.sql",
    "xs_mix.sql",
    "vav1_comfort_fault.sql",
    "vav2_night_setback.sql",
    "vav3_excessive_reheat.sql",
    "vav4_damper_full_open.sql",
    "vav5_airflow_bias.sql",
    "vav6_reheat_free_cool.sql",
    "vav7_min_airflow.sql",
    "vav_ahu_leave.sql",
    "vav_reheat.sql",
    "vav_reheat_leak.sql",
    "zone_co2_hi.sql",
    "zone_rh.sql",
    "zone_temp_sp.sql",
    "zone_comfort_pct.sql",
    "trim1_duct_static.sql",
    "trim3_hwst.sql",
    "trim4_chw_reset.sql",
) + MISC_UTIL_RULES
PILOT_ANALYTICS = (
    "zone_satisfied_fraction.sql",
    "motor_weekly_runtime.sql",
    "mech_cooling_oat_bins.sql",
)


def _fixture_doc() -> dict:
    return json.loads(FIXTURES.read_text(encoding="utf-8"))


def test_fixture_has_union_pilot_fault_keys():
    """Canonical JSON union (#2115 + #2112 + #2116) — siblings cherry-pick the same generator."""
    fault = _fixture_doc()["fault"]
    expected_count = 41
    assert len(fault) == expected_count, (
        f"expected {expected_count} fault pilot keys in fixture, got {len(fault)}"
    )


def test_slice_2116_snapshot_matches_checkout_expansion():
    snap = json.loads(
        (FIXTURES.parent / "textbook_pilot_slice_2116.json").read_text(encoding="utf-8")
    )["fault"]
    assert set(snap) == set(MISC_UTIL_RULES)
    for rule in MISC_UTIL_RULES:
        assert snap[rule] == _expanded_fault(rule), f"{rule}: slice snapshot must match checkout render"


def test_slice_snapshots_are_self_contained():
    """Union generator must not depend on worker branch refs in CI (CodeRabbit / coordinator)."""
    root = FIXTURES.parent
    for name, n in (("textbook_pilot_slice_2116.json", 14), ("textbook_pilot_slice_2112.json", 17)):
        doc = json.loads((root / name).read_text(encoding="utf-8"))
        assert len(doc["fault"]) == n


def _expanded_fault(rule: str) -> list[str]:
    sql = render_rule.load_rule_source(rule)
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip() and not ln.strip().startswith("--")]


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(ln for ln in sql.splitlines() if ln.strip() and not ln.lstrip().startswith("--"))


def _sql_quote(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _sql_inline(columns: list[tuple[str, str]], rows: list[tuple]) -> str:
    """Same empty-table / UNION ALL semantics as open_fdd.analytics.sql_runtime._inline."""

    def lit(value, sql_type: str) -> str:
        if value is None:
            return f"CAST(NULL AS {sql_type})"
        if sql_type == "TEXT":
            return _sql_quote(value)
        if sql_type == "INTEGER":
            return str(int(value))
        v = float(value)
        if not math.isfinite(v):
            raise ValueError("inline numbers must be finite")
        return f"CAST({v!r} AS DOUBLE PRECISION)"

    if not rows:
        cols = ", ".join(f"{lit(None, t)} AS {c}" for c, t in columns)
        return f"  SELECT {cols} WHERE 1 = 0"
    return "\n  UNION ALL\n".join(
        "  SELECT "
        + ", ".join(f"{lit(v, t)} AS {c}" for v, (c, t) in zip(row, columns))
        for row in rows
    )


def _motor_role_sql_parts() -> dict[str, str]:
    doc = json.loads((ROOT / "open_fdd" / "data" / "motor_roles.json").read_text(encoding="utf-8"))
    roles: dict[str, tuple[str, int]] = {}
    for fam in doc["families"]:
        for pref, key in ((1, "status"), (2, "command")):
            for role in fam[key]:
                roles[role] = (fam["family"], pref)
    status = [r for r, (_, pref) in roles.items() if pref == 1]
    whens = " ".join(f"WHEN {_sql_quote(r)} THEN {_sql_quote(f)}" for r, (f, _) in roles.items())
    return {
        "motor_roles": ", ".join(_sql_quote(r) for r in roles),
        "status_roles": ", ".join(_sql_quote(r) for r in status),
        "family_case": f"CASE role {whens} END",
    }


def _motor_probe_format() -> dict[str, str | int]:
    doc = json.loads((ROOT / "open_fdd" / "data" / "motor_roles.json").read_text(encoding="utf-8"))
    week_ms = 604_800_000
    weeks_kept = int(doc["max_weeks"])
    cap = (weeks_kept - 1) * week_ms + week_ms // 2
    gap_ms = int(round(3600.0 * 1000.0))
    empty_oat = [("equipment_id", "TEXT"), ("point_key", "TEXT")]
    return {
        **_motor_role_sql_parts(),
        "site_id": _sql_quote("local"),
        "equipment_filter": "",
        "window_filter": "",
        "ts_ms": "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)",
        "max_weeks": weeks_kept,
        "cap_ms": cap,
        "max_gap_ms": gap_ms,
        "oats": _sql_inline(empty_oat, []),
        "weeks": _sql_inline([("equipment_id", "TEXT"), ("week_ms", "INTEGER")], []),
        "occ": _sql_inline(
            [("equipment_id", "TEXT"), ("start_ms", "INTEGER"), ("end_ms", "INTEGER")], []
        ),
        "use_occ": 0,
    }


def _mech_oat_bin_edges_c() -> tuple[float, ...]:
    ns: dict = {}
    path = ROOT / "open_fdd" / "analytics" / "si_thresholds.py"
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
    return ns["MECH_OAT_BIN_EDGES_C"]


def _mech_probe_format() -> dict[str, str | int]:
    edges = _mech_oat_bin_edges_c()
    cases = " ".join(f"WHEN oat < {float(e)!r} THEN {i}" for i, e in enumerate(edges))
    cases += f" ELSE {len(edges)}"
    gap_ms = int(round(3600.0 * 1000.0))
    return {
        "candidates": _sql_inline(
            [
                ("equipment_id", "TEXT"),
                ("tier", "INTEGER"),
                ("alt", "INTEGER"),
                ("point_key", "TEXT"),
                ("kind", "TEXT"),
                ("thr", "DOUBLE PRECISION"),
            ],
            [],
        ),
        "gates": _sql_inline([("equipment_id", "TEXT"), ("point_key", "TEXT")], []),
        "oats": _sql_inline([("equipment_id", "TEXT"), ("point_key", "TEXT")], []),
        "ts_ms": "s.ts",
        "site_id": _sql_quote("local"),
        "window_filter": "",
        "max_gap_ms": gap_ms,
        "bin_cases": cases,
    }


def _render_analytics_from_raw(name: str, raw: str) -> str:
    """Expand fragments and substitute placeholders (canonical probe literals)."""
    body = _strip_sql_comments(render_analytics.expand_includes(raw, name))
    if name == "zone_satisfied_fraction.sql":
        return body.format(lo=repr(20.0), hi=repr(24.0), max_gap_ms=3600000, min_valid=10)
    if name == "motor_weekly_runtime.sql":
        return body.format(**_motor_probe_format())
    return body.format(**_mech_probe_format())


def _expanded_analytics(name: str, raw: str) -> list[str]:
    sql = _render_analytics_from_raw(name, raw)
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip()]


@pytest.mark.parametrize("rule", PILOT_RULES)
def test_pilot_expanded_sql_matches_pinned_baseline(rule: str):
    expected = _fixture_doc()["fault"][rule]
    assert _expanded_fault(rule) == expected, f"{rule}: expanded SQL must match pinned baseline"


@pytest.mark.parametrize("name", PILOT_ANALYTICS)
def test_analytics_pilot_expanded_sql_matches_pinned_baseline(name: str):
    expected = _fixture_doc()["analytics"][name]
    new_raw = (ROOT / "sql" / "analytics" / name).read_text(encoding="utf-8")
    assert _expanded_analytics(name, new_raw) == expected, f"{name}: expanded SQL must match pinned baseline"


def test_authored_line_check_script_passes():
    rc = subprocess.call(
        [sys.executable, str(ROOT / "scripts" / "check_authored_sql_lines.py"), "--check"],
        cwd=ROOT,
    )
    assert rc == 0


@pytest.mark.parametrize("rule", PILOT_RULES)
def test_pilot_has_no_dev_refs(rule: str):
    text = (render_rule.RULES_DIR / rule).read_text(encoding="utf-8")
    for needle in ("#20", "#19", "PR ", "cursor/", "pytest", "github"):
        assert needle not in text, f"{rule} must not reference {needle!r} in authored SQL"


@pytest.mark.parametrize("name", PILOT_ANALYTICS)
def test_analytics_pilot_has_no_dev_refs(name: str):
    text = (ROOT / "sql" / "analytics" / name).read_text(encoding="utf-8")
    for needle in ("#20", "#19", "PR ", "cursor/", "pytest", "github"):
        assert needle not in text, f"{name} must not reference {needle!r} in authored SQL"
