#!/usr/bin/env python3
"""Regenerate pinned expanded-SQL line baselines for textbook pilot parity tests.

Canonical union for overnight batch PRs **#2115**, **#2112**, and **#2116** (one generator + one JSON;
sibling branches cherry-pick — do not fork).

  python3 scripts/gen_textbook_pilot_fixtures.py
  python3 scripts/gen_textbook_pilot_fixtures.py --check

``release/5.1.3`` supplies the commit SHA and the three original fault pilots (unchanged expanded SQL).
``OPENFDD_MANIFEST_BASE_REF`` is for authored-SQL manifest ratchet only — not this generator. Sibling slices **#2116** / **#2112** load from committed snapshot JSON
(``tests/fixtures/textbook_pilot_slice_*.json``) — not worker branch tips. Rules on **#2115** render from the
working tree. Analytics pilots render from the working tree.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
sys.path.insert(0, str(ROOT / "sql" / "analytics"))
from textbook_fixture_expand import sql_normalized_tokens  # noqa: E402
import render_analytics  # noqa: E402
import render_rule  # noqa: E402

RELEASE_GIT_REF = "origin/release/5.1.3"
RELEASE_REF_LABEL = "release/5.1.3"
OUT = ROOT / "tests" / "fixtures" / "textbook_pilot_expanded_lines.json"
SLICE_2116 = ROOT / "tests" / "fixtures" / "textbook_pilot_slice_2116.json"
SLICE_2112 = ROOT / "tests" / "fixtures" / "textbook_pilot_slice_2112.json"

FAULT_BASELINE_RELEASE = (
    "econ1_stuck_closed.sql",
    "fc7_sat_low_heating.sql",
    "chw1_low_dt.sql",
)
FAULT_SLICES_2115 = (
    "fan_runtime_hours.sql",
    "fault_elapsed_hours.sql",
    "pid_hunt_1.sql",
    "vlv1_clg_valve_leak.sql",
    "xs_clip.sql",
    "xs_copy.sql",
    "xs_mix.sql",
)
FAULT_SLICES_2116 = (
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
FAULT_SLICES_2112 = (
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
)
FAULT_PILOT_ALL = FAULT_BASELINE_RELEASE + FAULT_SLICES_2115 + FAULT_SLICES_2116 + FAULT_SLICES_2112

# #2115 pilots pinned on the branch: pytest expands at this SHA (PR CI fetch-depth 1
# cannot reach the true authoring commit via ``git log``).
_FAULT_PROVENANCE_PIN: dict[str, str] = {
    "fault_elapsed_hours.sql": "b2e30c03c38aad39a93a706165d0ac613f4ce13c",
}

ANALYTICS = (
    "zone_satisfied_fraction.sql",
    "motor_weekly_runtime.sql",
    "mech_cooling_oat_bins.sql",
)

_release_sha_cache: str | None = None
_release_git_ref_cache: str | None = None

_RELEASE_REF_CANDIDATES = (
    RELEASE_GIT_REF,
    "release/5.1.3",
    "origin/release/5.1.3",
    "origin/release/5.1.2",
    "release/5.1.2",
    "HEAD",
)


def _pinned_fixture_release_sha() -> str:
    if not OUT.is_file():
        return ""
    try:
        return json.loads(OUT.read_text(encoding="utf-8")).get("release_sha", "").strip()
    except (json.JSONDecodeError, OSError, TypeError):
        return ""


def _release_ref_candidates() -> tuple[str, ...]:
    """Stable release baseline; pinned ``release_sha`` from the fixture before ``HEAD`` (shallow PR CI)."""
    pinned = _pinned_fixture_release_sha()
    headless = _RELEASE_REF_CANDIDATES[:-1]  # drop HEAD
    tail: tuple[str, ...] = ("HEAD",)
    if pinned:
        return headless + (pinned,) + tail
    return _RELEASE_REF_CANDIDATES


def clear_release_ref_cache() -> None:
    """Tests: reset cached release ref after env or fixture changes."""
    global _release_git_ref_cache, _release_sha_cache
    _release_git_ref_cache = None
    _release_sha_cache = None

_REF_LABELS = {
    "origin/release/5.1.3": "release/5.1.3",
    "release/5.1.3": "release/5.1.3",
    "origin/release/5.1.2": "release/5.1.2",
    "release/5.1.2": "release/5.1.2",
}


def _git_ref_exists(ref: str) -> bool:
    return (
        subprocess.call(
            ["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        == 0
    )


def _resolve_git_ref(candidates: tuple[str, ...], *, purpose: str) -> str:
    for ref in candidates:
        if ref and _git_ref_exists(ref):
            return ref
    joined = ", ".join(r for r in candidates if r)
    raise SystemExit(f"no git ref for {purpose} (tried: {joined})")


def _release_git_ref() -> str:
    global _release_git_ref_cache
    if _release_git_ref_cache is None:
        _release_git_ref_cache = _resolve_git_ref(
            _release_ref_candidates(), purpose="release baseline"
        )
    return _release_git_ref_cache


def _release_ref_label(git_ref: str) -> str:
    if git_ref in _REF_LABELS:
        return _REF_LABELS[git_ref]
    # PR CI sets OPENFDD_MANIFEST_BASE_REF to the merge-base / PR base commit SHA.
    if re.fullmatch(r"[0-9a-f]{40}", git_ref.lower()):
        return RELEASE_REF_LABEL
    return git_ref


def _rule_last_change_sha(rule: str) -> str:
    """Last commit that touched the rule template (stable across doc-only commits)."""
    path = f"sql/fdd/postgres/rules/{rule}"
    return subprocess.check_output(
        ["git", "log", "-1", "--format=%H", "--", path],
        text=True,
        cwd=ROOT,
    ).strip()


def _release_sha() -> str:
    global _release_sha_cache
    if _release_sha_cache is None:
        _release_sha_cache = subprocess.check_output(
            ["git", "rev-parse", _release_git_ref()], text=True, cwd=ROOT
        ).strip()
    return _release_sha_cache


def _git_show(path: str, ref: str) -> str:
    return subprocess.check_output(["git", "show", f"{ref}:{path}"], text=True, cwd=ROOT)


def _load_slice_snapshot(path: Path, rules: tuple[str, ...]) -> dict[str, list[str]]:
    if not path.is_file():
        raise SystemExit(f"{path.relative_to(ROOT)} missing (commit slice snapshot for union generator)")
    doc = json.loads(path.read_text(encoding="utf-8"))
    fault = doc.get("fault")
    if not isinstance(fault, dict):
        raise SystemExit(f"{path.relative_to(ROOT)} must contain a fault object")
    missing = [r for r in rules if r not in fault]
    if missing:
        raise SystemExit(f"{path.relative_to(ROOT)} missing fault keys: {missing}")
    return {rule: fault[rule] for rule in rules}


def _fault_lines(rule: str, source: str) -> list[str]:
    tmp = render_rule.RULES_DIR / f"_fixture_gen_{rule}"
    tmp.write_text(source, encoding="utf-8")
    try:
        sql = render_rule.load_rule_source(f"_fixture_gen_{rule}")
    finally:
        tmp.unlink(missing_ok=True)
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip() and not ln.strip().startswith("--")]


def _fault_from_release(rule: str, sha: str) -> list[str]:
    src = _git_show(f"sql/fdd/postgres/rules/{rule}", sha)
    return _fault_lines(rule, src)


def _fault_from_checkout(rule: str) -> list[str]:
    src = (render_rule.RULES_DIR / rule).read_text(encoding="utf-8")
    return _fault_lines(rule, src)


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


def _motor_probe_format(sha: str) -> dict[str, str | int]:
    doc = json.loads(_git_show("open_fdd/data/motor_roles.json", sha))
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


def _mech_probe_format(sha: str) -> dict[str, str | int]:
    ns: dict = {}
    src = _git_show("open_fdd/analytics/si_thresholds.py", sha)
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
        sql = body.format(**_motor_probe_format(sha))
    else:
        sql = body.format(**_mech_probe_format(sha))
    return [ln.rstrip() for ln in sql.splitlines() if ln.strip()]


def _fixture_payload(doc: dict) -> dict:
    return {"fault": doc["fault"], "analytics": doc["analytics"]}


def build_doc() -> dict:
    git_ref = _release_git_ref()
    sha = _release_sha()
    snap2116 = _load_slice_snapshot(SLICE_2116, FAULT_SLICES_2116)
    snap2112 = _load_slice_snapshot(SLICE_2112, FAULT_SLICES_2112)
    fault: dict[str, list[str]] = {}
    fault_provenance_sha: dict[str, str] = {}
    for rule in FAULT_BASELINE_RELEASE:
        fault[rule] = _fault_from_release(rule, sha)
    for rule in FAULT_SLICES_2116:
        fault[rule] = snap2116[rule]
    for rule in FAULT_SLICES_2112:
        fault[rule] = snap2112[rule]
    for rule in FAULT_SLICES_2115:
        checkout_lines = _fault_from_checkout(rule)
        fault[rule] = checkout_lines
        at_release = _fault_from_release(rule, sha)
        if sql_normalized_tokens(checkout_lines) != sql_normalized_tokens(at_release):
            fault_provenance_sha[rule] = _FAULT_PROVENANCE_PIN.get(rule, _rule_last_change_sha(rule))
    missing = [r for r in FAULT_PILOT_ALL if r not in fault]
    if missing:
        raise SystemExit(f"missing fault pilot keys after merge: {missing}")
    analytics: dict[str, list[str]] = {}
    for name in ANALYTICS:
        raw = (ROOT / "sql" / "analytics" / name).read_text(encoding="utf-8")
        analytics[name] = _analytics_lines(name, raw, sha)
    doc: dict = {
        "release_ref": _release_ref_label(git_ref),
        "release_sha": sha,
        "fault": fault,
        "analytics": analytics,
    }
    if fault_provenance_sha:
        doc["fault_provenance_sha"] = fault_provenance_sha
    return doc


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the fixture file differs from a fresh build",
    )
    args = parser.parse_args()
    doc = build_doc()
    if args.check:
        if not OUT.is_file():
            raise SystemExit(f"{OUT.relative_to(ROOT)} missing (run generator without --check)")
        have = json.loads(OUT.read_text(encoding="utf-8"))
        stale = _fixture_payload(have) != _fixture_payload(doc)
        for key in ("release_ref", "release_sha", "fault_provenance_sha"):
            if have.get(key) != doc.get(key):
                stale = True
        if stale:
            raise SystemExit(
                f"{OUT.relative_to(ROOT)} is stale (run python3 scripts/gen_textbook_pilot_fixtures.py)"
            )
        print(f"{OUT.relative_to(ROOT)} is up to date ({len(FAULT_PILOT_ALL)} fault pilots)")
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {OUT.relative_to(ROOT)} "
        f"({len(FAULT_PILOT_ALL)} fault + {len(ANALYTICS)} analytics pilots)"
    )


if __name__ == "__main__":
    main()
