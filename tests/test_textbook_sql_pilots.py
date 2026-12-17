"""Textbook SQL contract: pilot templates, parity, and authored line limits."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
sys.path.insert(0, str(ROOT / "sql" / "analytics"))
import render_analytics  # noqa: E402
import render_rule  # noqa: E402

PILOT_RULES = (
    "econ1_stuck_closed.sql",
    "fc7_sat_low_heating.sql",
    "chw1_low_dt.sql",
)
PILOT_ANALYTICS = (
    "zone_satisfied_fraction.sql",
    "motor_weekly_runtime.sql",
    "mech_cooling_oat_bins.sql",
)


def _expanded_fault(rule: str) -> list[str]:
    sql = render_rule.load_rule_source(rule)
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip() and not ln.strip().startswith("--")]


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(ln for ln in sql.splitlines() if ln.strip() and not ln.lstrip().startswith("--"))


def _render_analytics_from_raw(name: str, raw: str) -> str:
    """Expand fragments and substitute placeholders (canonical probe literals)."""
    body = _strip_sql_comments(render_analytics.expand_includes(raw, name))
    if name == "zone_satisfied_fraction.sql":
        return body.format(lo=repr(20.0), hi=repr(24.0), max_gap_ms=3600000, min_valid=10)
    if name == "motor_weekly_runtime.sql":
        from open_fdd.analytics.runtime_intervals import ELAPSED_MAX_GAP_SECONDS
        from open_fdd.analytics.sql_anomaly import DEFAULT_SITE
        from open_fdd.analytics.sql_runtime import _filters, _inline, cap_ms, check_max_weeks

        weeks_kept = check_max_weeks(None)
        gap_ms = int(round(ELAPSED_MAX_GAP_SECONDS * 1000.0))
        return body.format(
            **_filters("postgres", DEFAULT_SITE, None, None, None),
            max_weeks=weeks_kept,
            cap_ms=cap_ms(weeks_kept),
            max_gap_ms=gap_ms,
            oats=_inline([("equipment_id", "TEXT"), ("point_key", "TEXT")], []),
            weeks=_inline([("equipment_id", "TEXT"), ("week_ms", "INTEGER")], []),
            occ=_inline([("equipment_id", "TEXT"), ("start_ms", "INTEGER"), ("end_ms", "INTEGER")], []),
            use_occ=0,
        )
    from open_fdd.analytics.si_thresholds import MECH_OAT_BIN_EDGES_C
    from open_fdd.analytics.sql_anomaly import DEFAULT_SITE
    from open_fdd.analytics.sql_mech_cooling import build_plan
    from open_fdd.analytics.sql_runtime import TS_MS, _inline, _quote

    plan = build_plan([])
    cases = " ".join(f"WHEN oat < {float(e)!r} THEN {i}" for i, e in enumerate(MECH_OAT_BIN_EDGES_C))
    cases += f" ELSE {len(MECH_OAT_BIN_EDGES_C)}"
    gap_ms = int(round(3600.0 * 1000.0))
    return body.format(
        candidates=_inline(
            [("equipment_id", "TEXT"), ("tier", "INTEGER"), ("alt", "INTEGER"), ("point_key", "TEXT"),
             ("kind", "TEXT"), ("thr", "DOUBLE PRECISION")],
            plan.candidates,
        ),
        gates=_inline([("equipment_id", "TEXT"), ("point_key", "TEXT")], plan.gates),
        oats=_inline([("equipment_id", "TEXT"), ("point_key", "TEXT")], plan.oats),
        ts_ms=TS_MS["sqlite"],
        site_id=_quote(DEFAULT_SITE),
        window_filter="",
        max_gap_ms=gap_ms,
        bin_cases=cases,
    )


def _expanded_analytics(name: str, raw: str) -> list[str]:
    sql = _render_analytics_from_raw(name, raw)
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip()]


@pytest.mark.parametrize("rule", PILOT_RULES)
def test_pilot_expanded_sql_unchanged_vs_release(rule: str):
    release = subprocess.check_output(
        ["git", "show", f"origin/release/5.1.2:sql/fdd/postgres/rules/{rule}"],
        text=True,
        cwd=ROOT,
    )
    tmp = render_rule.RULES_DIR / "_textbook_parity_probe.sql"
    tmp.write_text(release, encoding="utf-8")
    try:
        old = _expanded_fault("_textbook_parity_probe.sql")
    finally:
        tmp.unlink(missing_ok=True)
    new = _expanded_fault(rule)
    assert old == new, f"{rule}: expanded SQL must match release/5.1.2 (parity)"


@pytest.mark.parametrize("name", PILOT_ANALYTICS)
def test_analytics_pilot_expanded_sql_unchanged_vs_release(name: str):
    release = subprocess.check_output(
        ["git", "show", f"origin/release/5.1.2:sql/analytics/{name}"],
        text=True,
        cwd=ROOT,
    )
    new_raw = (ROOT / "sql" / "analytics" / name).read_text(encoding="utf-8")
    old = _expanded_analytics(name, release)
    new = _expanded_analytics(name, new_raw)
    assert old == new, f"{name}: expanded SQL must match release/5.1.2 (parity)"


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
