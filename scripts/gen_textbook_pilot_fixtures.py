#!/usr/bin/env python3
"""Regenerate pinned expanded-SQL line baselines for textbook pilot parity tests.

Run once when release parity semantics change intentionally:
  python3 scripts/gen_textbook_pilot_fixtures.py
  python3 scripts/gen_textbook_pilot_fixtures.py --sha 892f7df0  # pin metadata only; faults from checkout
  python3 scripts/gen_textbook_pilot_fixtures.py --sha 4ad5a4f5 --faults-from-git

``--sha`` names the release commit recorded in checkout-fixture metadata (defaults to
``release/5.1.2``). Default output pins **checkout** expanded fault lines (what
``test_pilot_expanded_sql_matches_pinned_baseline`` compares exactly).

``--faults-from-git`` writes a **separate** release capture file only (never overwrites the
checkout baseline): ``tests/fixtures/textbook_pilot_release_at_sha_expanded_lines.json``.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
sys.path.insert(0, str(ROOT / "sql" / "analytics"))
import render_analytics  # noqa: E402
import render_rule  # noqa: E402
from scripts.textbook_fixture_expand import (  # noqa: E402
    expanded_fault_lines_at_sha,
)

RELEASE_REF = "release/5.1.2"
CHECKOUT_OUT = ROOT / "tests" / "fixtures" / "textbook_pilot_expanded_lines.json"
RELEASE_CAPTURE_OUT = (
    ROOT / "tests" / "fixtures" / "textbook_pilot_release_at_sha_expanded_lines.json"
)

FAULT = (
    "econ1_stuck_closed.sql",
    "fc7_sat_low_heating.sql",
    "chw1_low_dt.sql",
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
ANALYTICS = (
    "zone_satisfied_fraction.sql",
    "motor_weekly_runtime.sql",
    "mech_cooling_oat_bins.sql",
)


def _resolve_sha(sha_arg: str | None) -> tuple[str, str]:
    if sha_arg:
        full = subprocess.check_output(["git", "rev-parse", sha_arg], text=True, cwd=ROOT).strip()
        return sha_arg, full
    full = subprocess.check_output(["git", "rev-parse", RELEASE_REF], text=True, cwd=ROOT).strip()
    return RELEASE_REF, full


def _git_show(path: str, sha: str) -> str:
    return subprocess.check_output(["git", "show", f"{sha}:{path}"], text=True, cwd=ROOT)


def _fault_lines_from_checkout(rule: str) -> list[str]:
    sql = render_rule.load_rule_source(rule)
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip() and not ln.strip().startswith("--")]


def _fault_lines_from_git(rule: str, sha: str) -> list[str]:
    return expanded_fault_lines_at_sha(rule, sha)


def _strip_sql_comments(sql: str) -> str:
    return "\n".join(ln for ln in sql.splitlines() if ln.strip() and not ln.lstrip().startswith("--"))


def _sql_quote(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _sql_inline(columns: list[tuple[str, str]], rows: list[tuple]) -> str:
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


def _motor_probe_format(sha: str | None = None) -> dict[str, str | int]:
    doc = json.loads(_git_show("open_fdd/data/motor_roles.json", sha=sha))
    roles: dict[str, tuple[str, int]] = {}
    for fam in doc["families"]:
        for pref, key in ((1, "status"), (2, "command")):
            for role in fam[key]:
                roles[role] = (fam["family"], pref)
    status = [r for r, (_, pref) in roles.items() if pref == 1]
    whens = " ".join(
        f"WHEN {_sql_quote(r)} THEN {_sql_quote(f)}" for r, (f, _) in roles.items()
    )
    week_ms = 604_800_000
    weeks_kept = int(doc["max_weeks"])
    cap = (weeks_kept - 1) * week_ms + week_ms // 2
    gap_ms = int(round(3600.0 * 1000.0))
    empty_oat = [("equipment_id", "TEXT"), ("point_key", "TEXT")]
    return {
        "motor_roles": ", ".join(_sql_quote(r) for r in roles),
        "status_roles": ", ".join(_sql_quote(r) for r in status),
        "family_case": f"CASE role {whens} END",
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


def _mech_probe_format(sha: str | None = None) -> dict[str, str | int]:
    ns: dict = {}
    src = _git_show("open_fdd/analytics/si_thresholds.py", sha=sha)
    exec(compile(src, "open_fdd/analytics/si_thresholds.py", "exec"), ns)
    edges = ns["MECH_OAT_BIN_EDGES_C"]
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


def _analytics_lines(name: str, raw: str, sha: str) -> list[str]:
    body = _strip_sql_comments(render_analytics.expand_includes(raw, name))
    if name == "zone_satisfied_fraction.sql":
        sql = body.format(lo=repr(20.0), hi=repr(24.0), max_gap_ms=3600000, min_valid=10)
    elif name == "motor_weekly_runtime.sql":
        sql = body.format(**_motor_probe_format(sha=sha))
    else:
        sql = body.format(**_mech_probe_format(sha=sha))
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sha",
        metavar="REF",
        help=f"Git ref for release_sha metadata (default: {RELEASE_REF})",
    )
    parser.add_argument(
        "--faults-from-git",
        action="store_true",
        help="Write release-at-SHA fault expansion to the separate release capture fixture only",
    )
    args = parser.parse_args()
    release_ref, sha = _resolve_sha(args.sha)

    if args.faults_from_git:
        doc = {
            "release_ref": release_ref if args.sha else RELEASE_REF,
            "release_sha": sha,
            "fault": {rule: _fault_lines_from_git(rule, sha) for rule in FAULT},
        }
        out_path = RELEASE_CAPTURE_OUT
    else:
        doc = {
            "release_ref": release_ref if args.sha else RELEASE_REF,
            "release_sha": sha,
            "fault": {rule: _fault_lines_from_checkout(rule) for rule in FAULT},
            "analytics": {},
        }
        for name in ANALYTICS:
            src = (ROOT / "sql" / "analytics" / name).read_text(encoding="utf-8")
            doc["analytics"][name] = _analytics_lines(name, src, sha)
        out_path = CHECKOUT_OUT

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
