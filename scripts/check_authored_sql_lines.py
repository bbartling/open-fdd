#!/usr/bin/env python3
"""CI gate for textbook authored SQL (10–20 lines, anti-cramming).

Contract pilots (#2107): ``--check`` enforces six templates (three fault + three analytics) at 10–20 authored lines.
Full inventory (agent spec): ``--inventory`` enforces 10–20 lines on all **92** FDD rules and **22** analytics
files (114 computations), ratcheting ``sql/authored_sql_manifest.json`` until refactor completes.

No line-count exemptions: every authored file in both trees is in the 10–20 band or grandfathered.
Counts every physical line (comments included). Expanded render output is not measured.
"""
from __future__ import annotations

import argparse
from typing import Literal
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULES_DIR = ROOT / "sql/fdd/postgres/rules"
ANALYTICS_DIR = ROOT / "sql/analytics"
FRAGMENT_DIRS = (
    ROOT / "sql/fdd/postgres/fragments",
    ROOT / "sql/analytics/fragments",
)
REGISTRY = ROOT / "sql/fdd/registry.yaml"
MANIFEST = ROOT / "sql/authored_sql_manifest.json"
AUTHORED_JSON = ROOT / "open_fdd/data/rule_authored_sql.json"

FDD_RULE_COUNT = 92
ANALYTICS_COUNT = 22
COMPUTATIONS_TOTAL = FDD_RULE_COUNT + ANALYTICS_COUNT

AUTHORED_MIN = 10
AUTHORED_MAX = 20
PILOT_RULES = frozenset(
    {
        "econ1_stuck_closed.sql",
        "fc7_sat_low_heating.sql",
        "chw1_low_dt.sql",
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
    }
)
PILOT_ANALYTICS = frozenset(
    {
        "zone_satisfied_fraction.sql",
        "motor_weekly_runtime.sql",
        "mech_cooling_oat_bins.sql",
    }
)
# Authored (unexpanded, comment-stripped) must name thresholds/comparisons — not opaque band_fault arms.
PREDICATE_VISIBLE_FAULT: dict[str, tuple[str, ...]] = {
    "vav2_night_setback.sql": ("SETBACK_HI", "portable_unoccupied"),
    "vav1_comfort_fault.sql": ("ZONE_T_LO", "ZONE_T_HI"),
    "zone_co2_hi.sql": ("CO2_HIGH_PPM",),
    "zone_rh.sql": ("RH_LO", "RH_HI", "judged"),
    "zone_temp_sp.sql": ("TEMP_TOL", "COALESCE"),
}
MAX_PHYS_LINE_LEN = 240

ISSUE_REF = re.compile(r"#\d{3,5}\b")
DEV_REF = re.compile(
    r"(?i)\b(?:pull/\d+|PR\s*#|github\.com/[^\s]+|cursor/|release/[\w.]+|parity-stress|pytest\b|TODO\b|FIXME\b)"
)
FRAGMENT_BANNED = re.compile(
    r"(?i)(?:\bPR\s*#|pull/\d+|github\.com/|cursor/|parity-stress|pytest\b|Synth-\d+|AHU_CASE)"
)
_NEVER_GRANDFATHER_MARKERS = ("dev/PR reference",)
TRUNCATION = re.compile(r"(?i)(\.\.\.|truncat|omitted|\bsnippet\b)")
COMMENT_TRUNCATION = re.compile(r"(?i)(\.\.\.|\.\.\.\s*omitted\b|\btruncat(?:e|ed|ion)?\b)")
CRAM_CASES = re.compile(r"\bCASE\b", re.IGNORECASE)
CRAM_WHEN = re.compile(r"\bWHEN\b", re.IGNORECASE)
_NESTED_CASE = re.compile(r"\(\s*CASE\b.*?END\s*\)", re.IGNORECASE | re.DOTALL)


def _split_sql_code_and_comment(line: str) -> tuple[str, str]:
    """Split on the first ``--`` not inside a single-quoted SQL string."""
    in_single = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "'" and not in_single:
            in_single = True
            i += 1
            continue
        if ch == "'" and in_single:
            if i + 1 < len(line) and line[i + 1] == "'":
                i += 2
                continue
            in_single = False
            i += 1
            continue
        if not in_single and ch == "-" and i + 1 < len(line) and line[i + 1] == "-":
            return line[:i].strip(), line[i + 2 :].lstrip()
        i += 1
    return line.strip(), ""


def _top_level_case_count(line: str) -> int:
    """Count CASE keywords after stripping one level of parenthesized nested CASE…END."""
    stripped = line
    while True:
        new = _NESTED_CASE.sub("", stripped, count=1)
        if new == stripped:
            break
        stripped = new
    return len(CRAM_CASES.findall(stripped))


def authored_line_count(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        raise SystemExit(f"missing trailing newline: {path}")
    return len(text.splitlines())


def _load_registry() -> dict[str, str]:
    try:
        import yaml
    except ImportError as exc:
        raise SystemExit("PyYAML required: pip install pyyaml") from exc
    data = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for entry in data.get("rules") or []:
        rid, sf = entry.get("rule_id"), entry.get("sql_file")
        if rid and sf:
            out[str(rid)] = str(sf)
    return out


def _load_analytics() -> dict[str, str]:
    """analytics id (file stem) -> ``*.sql`` filename under sql/analytics/."""
    out: dict[str, str] = {}
    for path in sorted(ANALYTICS_DIR.glob("*.sql")):
        out[path.stem] = path.name
    return out


def _comment_reference_errors(sql_file: str, line_no: int, comment: str) -> list[str]:
    """Pinned violation text includes the full comment so swaps fail unless re-baselined."""
    errs: list[str] = []
    s = comment.strip()
    if DEV_REF.search(s) or re.search(r"(?i)\bPR\s*#", s):
        errs.append(f"{sql_file}:{line_no}: dev/PR reference in authored SQL comment: {s}")
    if FRAGMENT_BANNED.search(s):
        errs.append(f"{sql_file}:{line_no}: dev/PR/test reference in authored SQL comment: {s}")
    if ISSUE_REF.search(s):
        errs.append(f"{sql_file}:{line_no}: issue citation in authored SQL comment: {s}")
    if COMMENT_TRUNCATION.search(s):
        errs.append(f"{sql_file}:{line_no}: truncation marker in authored SQL comment")
    return errs


def _structure_errors(sql_file: str, text: str) -> list[str]:
    errors = []
    for i, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if len(line) > MAX_PHYS_LINE_LEN:
            errors.append(f"{sql_file}:{i}: line length {len(line)} > {MAX_PHYS_LINE_LEN}")
        s = line.strip()
        if s.startswith("--"):
            errors.extend(_comment_reference_errors(sql_file, i, s))
            continue
        code, inline_comment = _split_sql_code_and_comment(s)
        code_stripped = code.strip()
        if _top_level_case_count(code_stripped) >= 2:
            errors.append(f"{sql_file}:{i}: multiple CASE on one line")
        if len(CRAM_WHEN.findall(code_stripped)) >= 4:
            errors.append(f"{sql_file}:{i}: four or more WHEN on one line")
        if ";" in code_stripped.rstrip(";"):
            errors.append(f"{sql_file}:{i}: multiple statements on one line")
        if TRUNCATION.search(code):
            errors.append(f"{sql_file}:{i}: truncation marker in SQL")
        if inline_comment.strip():
            errors.extend(_comment_reference_errors(sql_file, i, f"-- {inline_comment.strip()}"))
        if DEV_REF.search(s) or re.search(r"(?i)\bPR\s*#", s):
            errors.append(f"{sql_file}:{i}: dev/PR reference in authored SQL")
        if FRAGMENT_BANNED.search(s):
            errors.append(f"{sql_file}:{i}: dev/PR/test reference in authored SQL")
    return errors


def _normalize_pending_structure(
    raw: list | dict | None,
    resolve: dict[str, tuple[str, Path]],
) -> dict[str, list[str]]:
    """Legacy manifest stored a list of ids; v2 stores id -> sorted violation strings."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return {k: sorted(v if isinstance(v, list) else []) for k, v in raw.items()}
    out: dict[str, list[str]] = {}
    for item_id in raw:
        if item_id not in resolve:
            out[item_id] = []
            continue
        fname, path = resolve[item_id]
        if path.is_file():
            out[item_id] = sorted(_structure_errors(fname, path.read_text(encoding="utf-8")))
        else:
            out[item_id] = []
    return out


def _load_manifest() -> dict:
    if not MANIFEST.is_file():
        return {"version": 2, "fdd": {"pending_lines": {}, "pending_structure": {}}, "analytics": {"pending_lines": {}, "pending_structure": {}}}
    mf = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if mf.get("version", 1) < 2:
        return {
            "version": 2,
            "fdd": {"pending_lines": mf.get("pending_lines") or {}, "pending_structure": {}},
            "analytics": {"pending_lines": {}, "pending_structure": {}},
        }
    return mf


def _section(mf: dict, key: str, resolve: dict[str, tuple[str, Path]]) -> dict:
    sec = mf.get(key) or {}
    return {
        "pending_lines": sec.get("pending_lines") or {},
        "pending_structure": _normalize_pending_structure(sec.get("pending_structure"), resolve),
    }


def _inventory_resolve_maps() -> tuple[dict[str, tuple[str, Path]], dict[str, tuple[str, Path]]]:
    by_rule = _load_registry()
    by_an = _load_analytics()
    fdd = {rid: (fname, RULES_DIR / fname) for rid, fname in by_rule.items()}
    an = {aid: (fname, ANALYTICS_DIR / fname) for aid, fname in by_an.items()}
    return fdd, an


def _partition_structure_errors(errs: list[str]) -> tuple[list[str], list[str]]:
    fatal = [e for e in errs if any(marker in e for marker in _NEVER_GRANDFATHER_MARKERS)]
    rest = [e for e in errs if e not in fatal]
    return fatal, rest


def _structure_gate_errors(
    item_id: str,
    fname: str,
    text: str,
    pending_structure: dict[str, list[str]],
) -> list[str]:
    current = _structure_errors(fname, text)
    fatal, rest = _partition_structure_errors(current)
    if fatal:
        return fatal
    baseline = pending_structure.get(item_id)
    if baseline is None:
        return rest
    baseline_set = set(baseline)
    current_set = set(rest)
    extra = sorted(current_set - baseline_set)
    return [f"{item_id}: new structure violation (not grandfathered): {v}" for v in extra]


def _line_check(
    errors: list[str],
    label: str,
    item_id: str,
    fname: str,
    path: Path,
    pending_lines: dict[str, int],
    pending_structure: dict[str, list[str]],
) -> None:
    if not path.is_file():
        errors.append(f"missing authored SQL for {label} {item_id}: {fname}")
        return
    text = path.read_text(encoding="utf-8")
    n = authored_line_count(path)
    if n < AUTHORED_MIN:
        errors.append(
            f"{item_id} ({fname}): authored lines {n} below minimum {AUTHORED_MIN} "
            "(grandfather ceilings apply only above the 20-line cap)"
        )
    if item_id in pending_lines:
        ceiling = int(pending_lines[item_id])
        if ceiling <= AUTHORED_MAX:
            errors.append(
                f"{item_id} ({fname}): pending_lines ceiling {ceiling} invalid "
                f"(grandfather only for files still above {AUTHORED_MAX} lines)"
            )
        if AUTHORED_MIN <= n <= AUTHORED_MAX:
            errors.append(
                f"{item_id} ({fname}): {n} lines is in band but still listed in pending_lines; "
                "shrink SQL and run scripts/check_authored_sql_lines.py --write-manifest"
            )
        if n > ceiling:
            errors.append(f"{item_id} ({fname}): authored lines {n} exceeds grandfather ceiling {ceiling}")
        elif n != ceiling:
            errors.append(
                f"{item_id} ({fname}): pending_lines ceiling {ceiling} must equal live authored lines {n} "
                "(cannot inflate grandfather ceiling above current file; shrink SQL and --write-manifest)"
            )
    elif n > AUTHORED_MAX:
        errors.append(
            f"{item_id} ({fname}): authored SQL must be {AUTHORED_MIN}–{AUTHORED_MAX} lines (got {n}); "
            "refactor or run scripts/check_authored_sql_lines.py --write-manifest only when intentionally grandfathering"
        )
    errors.extend(_structure_gate_errors(item_id, fname, text, pending_structure))


def _fragment_must_audit(path: Path) -> bool:
    return path.parent.name == "fragments"


def _dev_reference_errors(sql_file: str, text: str) -> list[str]:
    """Dev/PR/test references in audited fragments (issue #NNN in legacy FDD fragments is ignored)."""
    errors = []
    for i, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        s = line.strip()
        if FRAGMENT_BANNED.search(s) or DEV_REF.search(s):
            errors.append(f"{sql_file}:{i}: dev/PR/test/branch reference in SQL fragment: {s}")
    return errors


def _check_fragments(errors: list[str]) -> None:
    for frag_dir in FRAGMENT_DIRS:
        if not frag_dir.is_dir():
            continue
        for path in sorted(frag_dir.glob("*.sql")):
            if not _fragment_must_audit(path):
                continue
            errors.extend(_dev_reference_errors(path.name, path.read_text(encoding="utf-8")))


def _compute_live_counts(
    pending_fdd_lines: dict[str, int],
    pending_an_lines: dict[str, int],
    pending_fdd_struct: dict[str, list[str]],
    pending_an_struct: dict[str, list[str]],
) -> dict[str, int]:
    by_rule = _load_registry()
    by_an = _load_analytics()
    lines_ok = 0
    both_ok = 0
    for rid, fname in by_rule.items():
        path = RULES_DIR / fname
        if not path.is_file():
            continue
        n = authored_line_count(path)
        text = path.read_text(encoding="utf-8")
        in_band = AUTHORED_MIN <= n <= AUTHORED_MAX
        struct_clean = not _structure_gate_errors(rid, fname, text, pending_fdd_struct)
        if in_band:
            lines_ok += 1
        if in_band and struct_clean:
            both_ok += 1
    for aid, fname in by_an.items():
        path = ANALYTICS_DIR / fname
        if not path.is_file():
            continue
        n = authored_line_count(path)
        text = path.read_text(encoding="utf-8")
        in_band = AUTHORED_MIN <= n <= AUTHORED_MAX
        struct_clean = not _structure_gate_errors(aid, fname, text, pending_an_struct)
        if in_band:
            lines_ok += 1
        if in_band and struct_clean:
            both_ok += 1
    return {"lines_in_band": lines_ok, "lines_and_structure": both_ok}


def _pending_lines_union(mf: dict) -> dict[str, int]:
    fdd = mf.get("fdd") or {}
    an = mf.get("analytics") or {}
    out = {**(fdd.get("pending_lines") or {}), **(an.get("pending_lines") or {})}
    return {k: int(v) for k, v in out.items()}


def _pending_structure_union(mf: dict, fdd_r: dict, an_r: dict) -> dict[str, list[str]]:
    fdd = mf.get("fdd") or {}
    an = mf.get("analytics") or {}
    return {
        **_normalize_pending_structure(fdd.get("pending_structure"), fdd_r),
        **_normalize_pending_structure(an.get("pending_structure"), an_r),
    }


def _manifest_base_ref() -> str | None:
    ref = os.environ.get("OPENFDD_MANIFEST_BASE_REF", "").strip()
    if ref:
        return ref
    try:
        return (
            subprocess.check_output(
                ["git", "merge-base", "HEAD", "origin/release/5.1.2"],
                cwd=ROOT,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            or None
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _load_manifest_json_at_ref(ref: str) -> dict | Literal["missing"] | None:
    """Return parsed manifest, ``missing`` when the file is absent at *ref*, or ``None`` on ref/read errors."""
    try:
        subprocess.check_output(
            ["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    proc = subprocess.run(
        ["git", "show", f"{ref}:sql/authored_sql_manifest.json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        err = (proc.stderr or "").lower()
        if "does not exist" in err or "exists on disk, but not" in err or "bad revision" in err:
            return "missing"
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def _validate_manifest_ratchet_ci(errors: list[str], head_mf: dict, fdd_r: dict, an_r: dict) -> None:
    ref = _manifest_base_ref()
    if not ref:
        return
    loaded = _load_manifest_json_at_ref(ref)
    if loaded is None:
        errors.append(
            f"manifest ratchet: cannot resolve base ref or read sql/authored_sql_manifest.json at {ref}"
        )
        return
    if loaded == "missing":
        return
    base_mf = loaded
    base_lines = _pending_lines_union(base_mf)
    head_lines = _pending_lines_union(head_mf)
    for key, val in head_lines.items():
        if val <= AUTHORED_MAX:
            errors.append(
                f"manifest ratchet: pending_lines {key}={val} invalid (grandfather only above {AUTHORED_MAX} lines)"
            )
        if key not in base_lines:
            errors.append(
                f"manifest ratchet: new pending_lines exemption {key} ({val}); not allowed without owner review"
            )
        elif val > base_lines[key]:
            errors.append(
                f"manifest ratchet: raised pending_lines ceiling for {key}: {base_lines[key]} -> {val}"
            )
    base_struct = _pending_structure_union(base_mf, fdd_r, an_r)
    head_struct = _pending_structure_union(head_mf, fdd_r, an_r)
    for key in head_struct:
        if key not in base_struct:
            errors.append(f"manifest ratchet: new pending_structure baseline for {key}")
        else:
            extra = set(head_struct[key]) - set(base_struct[key])
            for v in sorted(extra):
                errors.append(f"manifest ratchet: expanded structure exemption for {key}: {v}")


def _validate_manifest_drift(errors: list[str], mf: dict, live: dict[str, int]) -> None:
    stored_both = int(mf.get("compliant_count", -1))
    stored_lines = int(mf.get("compliant_lines_count", stored_both))
    if stored_both != live["lines_and_structure"]:
        errors.append(
            f"manifest compliant_count drift: stored {stored_both}, "
            f"live lines+structure {live['lines_and_structure']} (re-run --write-manifest after shrink)"
        )
    if stored_lines != live["lines_in_band"]:
        errors.append(
            f"manifest compliant_lines_count drift: stored {stored_lines}, live lines-in-band {live['lines_in_band']}"
        )


def _authored_body_no_comments(path: Path) -> str:
    return "\n".join(
        ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("--")
    )


def _check_predicate_visibility(errors: list[str]) -> None:
    for fname, need in PREDICATE_VISIBLE_FAULT.items():
        path = RULES_DIR / fname
        if not path.is_file():
            continue
        body = _authored_body_no_comments(path)
        if re.search(r"\bELSE\s+band_fault\b", body):
            errors.append(f"{fname}: fault predicate must be visible in authored SQL (found ELSE band_fault)")
        for token in need:
            if token not in body:
                errors.append(f"{fname}: authored SQL must reference {token} (predicate visibility gate)")


def _check_pilots(errors: list[str]) -> None:
    _check_predicate_visibility(errors)
    for name in sorted(PILOT_RULES):
        path = RULES_DIR / name
        if not path.is_file():
            errors.append(f"missing pilot fault template {name}")
            continue
        n = authored_line_count(path)
        if n < AUTHORED_MIN or n > AUTHORED_MAX:
            errors.append(f"{name}: {n} authored lines (need {AUTHORED_MIN}–{AUTHORED_MAX})")
        errors.extend(_structure_errors(name, path.read_text(encoding="utf-8")))
    for name in sorted(PILOT_ANALYTICS):
        path = ANALYTICS_DIR / name
        if not path.is_file():
            errors.append(f"missing pilot analytics template {name}")
            continue
        n = authored_line_count(path)
        if n < AUTHORED_MIN or n > AUTHORED_MAX:
            errors.append(f"{name}: {n} authored lines (need {AUTHORED_MIN}–{AUTHORED_MAX})")
        errors.extend(_structure_errors(name, path.read_text(encoding="utf-8")))


def _check_inventory(errors: list[str]) -> None:
    fdd_resolve, an_resolve = _inventory_resolve_maps()
    mf = _load_manifest()
    fdd_sec = _section(mf, "fdd", fdd_resolve)
    an_sec = _section(mf, "analytics", an_resolve)
    pending_fdd = fdd_sec["pending_lines"]
    pending_fdd_struct = fdd_sec["pending_structure"]
    pending_an = an_sec["pending_lines"]
    pending_an_struct = an_sec["pending_structure"]

    live = _compute_live_counts(pending_fdd, pending_an, pending_fdd_struct, pending_an_struct)
    _validate_manifest_ratchet_ci(errors, mf, fdd_resolve, an_resolve)
    _validate_manifest_drift(errors, mf, live)

    by_rule = _load_registry()
    if len(by_rule) != FDD_RULE_COUNT:
        errors.append(f"registry has {len(by_rule)} rules, expected {FDD_RULE_COUNT}")
    for rid, fname in sorted(by_rule.items()):
        _line_check(
            errors, "rule", rid, fname, RULES_DIR / fname,
            pending_fdd, pending_fdd_struct,
        )

    by_an = _load_analytics()
    if len(by_an) != ANALYTICS_COUNT:
        errors.append(f"sql/analytics has {len(by_an)} files, expected {ANALYTICS_COUNT}")
    for aid, fname in sorted(by_an.items()):
        _line_check(
            errors, "analytic", aid, fname, ANALYTICS_DIR / fname,
            pending_an, pending_an_struct,
        )

    _check_fragments(errors)

    if AUTHORED_JSON.is_file():
        data = json.loads(AUTHORED_JSON.read_text(encoding="utf-8"))
        rules = data.get("rules") or {}
        for rid, fname in by_rule.items():
            disk = (RULES_DIR / fname).read_text(encoding="utf-8")
            entry = rules.get(rid)
            if not entry:
                errors.append(f"missing rule_authored_sql.json entry for {rid}")
            elif entry.get("sql") != disk:
                errors.append(f"rule_authored_sql.json stale for {rid} (run scripts/nf/sync_pypi_data.py)")


def _assert_manifest_ratchet(
    old_mf: dict,
    new_fdd_lines: dict[str, int],
    new_an_lines: dict[str, int],
    new_fdd_struct: dict[str, list[str]],
    new_an_struct: dict[str, list[str]],
    *,
    force: bool,
) -> None:
    if force or not old_mf:
        return
    old_fdd = old_mf.get("fdd") or {}
    old_an = old_mf.get("analytics") or {}
    old_lines = {**(old_fdd.get("pending_lines") or {}), **(old_an.get("pending_lines") or {})}
    new_lines = {**new_fdd_lines, **new_an_lines}
    for key, val in new_lines.items():
        if int(val) <= AUTHORED_MAX:
            raise SystemExit(
                f"refusing pending_lines {key}={val} (grandfather only above {AUTHORED_MAX} authored lines)"
            )
        if key not in old_lines:
            raise SystemExit(
                f"refusing new pending_lines grandfather for {key} ({val} lines); "
                "use --force-manifest-write only when Ben approves a new exemption"
            )
        if int(val) > int(old_lines[key]):
            raise SystemExit(
                f"refusing to raise pending_lines ceiling for {key}: {old_lines[key]} -> {val}"
            )
    old_fdd_r, old_an_r = _inventory_resolve_maps()
    old_struct = {
        **_normalize_pending_structure(old_fdd.get("pending_structure"), old_fdd_r),
        **_normalize_pending_structure(old_an.get("pending_structure"), old_an_r),
    }
    new_struct = {**new_fdd_struct, **new_an_struct}
    for key, viols in new_struct.items():
        if key not in old_struct:
            raise SystemExit(
                f"refusing new pending_structure baseline for {key}; "
                "use --force-manifest-write only when Ben approves a new exemption"
            )
        extra = sorted(set(viols) - set(old_struct[key]))
        if extra:
            raise SystemExit(
                f"refusing expanded pending_structure for {key}: {extra}; "
                "use --force-manifest-write only when Ben approves a new exemption"
            )


def _write_manifest(*, force: bool) -> None:
    fdd_resolve, an_resolve = _inventory_resolve_maps()
    old_mf = _load_manifest() if MANIFEST.is_file() else {}

    def in_band(path: Path) -> bool:
        n = authored_line_count(path)
        return AUTHORED_MIN <= n <= AUTHORED_MAX

    pending_fdd: dict[str, int] = {}
    pending_fdd_struct: dict[str, list[str]] = {}
    compliant_fdd = 0
    pilot_fdd_ok = 0
    by_rule = _load_registry()
    for rid, fname in sorted(by_rule.items()):
        path = RULES_DIR / fname
        n = authored_line_count(path)
        text = path.read_text(encoding="utf-8")
        struct = sorted(_structure_errors(fname, text))
        if fname in PILOT_RULES:
            if in_band(path) and not struct:
                pilot_fdd_ok += 1
        if n > AUTHORED_MAX:
            pending_fdd[rid] = n
        elif not struct and AUTHORED_MIN <= n <= AUTHORED_MAX:
            compliant_fdd += 1
        if struct:
            pending_fdd_struct[rid] = struct

    pending_an: dict[str, int] = {}
    pending_an_struct: dict[str, list[str]] = {}
    compliant_an = 0
    pilot_an_ok = 0
    by_an = _load_analytics()
    for aid, fname in sorted(by_an.items()):
        path = ANALYTICS_DIR / fname
        n = authored_line_count(path)
        text = path.read_text(encoding="utf-8")
        struct = sorted(_structure_errors(fname, text))
        if fname in PILOT_ANALYTICS:
            if in_band(path) and not struct:
                pilot_an_ok += 1
        if n > AUTHORED_MAX:
            pending_an[aid] = n
        elif not struct and AUTHORED_MIN <= n <= AUTHORED_MAX:
            compliant_an += 1
        if struct:
            pending_an_struct[aid] = struct

    _assert_manifest_ratchet(old_mf, pending_fdd, pending_an, pending_fdd_struct, pending_an_struct, force=force)

    live = _compute_live_counts(pending_fdd, pending_an, pending_fdd_struct, pending_an_struct)
    both_ok = live["lines_and_structure"]
    lines_ok = live["lines_in_band"]

    mf = {
        "version": 2,
        "_doc": "Ratchet until all 114 computations are 10–20 authored lines with structure clean. "
        "pending_* must shrink only (--write-manifest refuses new keys/raised ceilings unless --force-manifest-write). "
        "pending_structure maps id -> exact grandfathered violation strings; new violations fail CI.",
        "computations_total": COMPUTATIONS_TOTAL,
        "min_lines": AUTHORED_MIN,
        "max_lines": AUTHORED_MAX,
        "compliant_count": both_ok,
        "compliant_lines_count": lines_ok,
        "fdd": {
            "rule_count": FDD_RULE_COUNT,
            "compliant_count": compliant_fdd,
            "pending_lines": pending_fdd,
            "pending_structure": {k: pending_fdd_struct[k] for k in sorted(pending_fdd_struct)},
        },
        "analytics": {
            "file_count": ANALYTICS_COUNT,
            "compliant_count": compliant_an,
            "pending_lines": pending_an,
            "pending_structure": {k: pending_an_struct[k] for k in sorted(pending_an_struct)},
        },
    }
    MANIFEST.write_text(json.dumps(mf, indent=2) + "\n", encoding="utf-8")
    try:
        mf_label = MANIFEST.relative_to(ROOT)
    except ValueError:
        mf_label = MANIFEST
    print(
        f"wrote {mf_label}: {both_ok}/{COMPUTATIONS_TOTAL} lines+structure, "
        f"{lines_ok}/{COMPUTATIONS_TOTAL} lines-in-band (fdd compliant {compliant_fdd}, analytics {compliant_an}, "
        f"pilots {pilot_fdd_ok}+{pilot_an_ok})",
        file=sys.stderr,
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="enforce pilot templates (contract)")
    ap.add_argument("--inventory", action="store_true", help="enforce full 114-computation inventory + manifest")
    ap.add_argument("--write-manifest", action="store_true", help="refresh sql/authored_sql_manifest.json")
    ap.add_argument(
        "--force-manifest-write",
        action="store_true",
        help="allow new grandfather keys or higher pending_lines ceilings (owner-approved only)",
    )
    args = ap.parse_args()
    if args.write_manifest:
        _write_manifest(force=args.force_manifest_write)
        return 0
    if not args.check and not args.inventory:
        ap.error("pass --check and/or --inventory (or --write-manifest)")
    errors: list[str] = []
    if args.check:
        _check_pilots(errors)
    if args.inventory:
        _check_inventory(errors)
    if errors:
        for msg in errors:
            print(msg, file=sys.stderr)
        return 1
    parts = []
    if args.check:
        parts.append(f"pilots OK ({len(PILOT_RULES)} fault + {len(PILOT_ANALYTICS)} analytics)")
    if args.inventory:
        fdd_r, an_r = _inventory_resolve_maps()
        mf = _load_manifest()
        fdd_sec = _section(mf, "fdd", fdd_r)
        an_sec = _section(mf, "analytics", an_r)
        live = _compute_live_counts(
            fdd_sec["pending_lines"], an_sec["pending_lines"],
            fdd_sec["pending_structure"], an_sec["pending_structure"],
        )
        parts.append(
            f"inventory OK ({live['lines_and_structure']}/{COMPUTATIONS_TOTAL} lines+structure, "
            f"{live['lines_in_band']}/{COMPUTATIONS_TOTAL} lines-in-band)"
        )
    print("authored SQL: " + ", ".join(parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
