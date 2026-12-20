"""Row-wise comparison helpers for conformance oracles."""
from __future__ import annotations

import json

from open_fdd.parity.policy import _finite

DEFAULT_ABS_TOL = 1e-4
DEFAULT_REL_TOL = 1e-6

REQUIRED_ROW_KEYS = ("equipment_id",)


def row_key(row: dict) -> tuple:
    return (row.get("equipment_id", ""), row.get("series_id", ""), row.get("sensor_role", ""))


def sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=row_key)


def _row_fingerprint(row: dict) -> str:
    return json.dumps(row, sort_keys=True, default=str)


def _validate_and_group(rows: list[dict], *, side: str) -> tuple[list[str], dict[tuple, list[dict]]]:
    """Check required keys, multiplicity, and group without silently collapsing duplicates."""
    problems: list[str] = []
    grouped: dict[tuple, list[dict]] = {}
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            problems.append(f"{side}[{idx}]: expected dict row")
            continue
        for key in REQUIRED_ROW_KEYS:
            if key not in row:
                problems.append(f"{side}[{idx}]: required column {key!r} omitted")
            elif row[key] in (None, ""):
                problems.append(f"{side}[{idx}]: required column {key!r} empty")
        grouped.setdefault(row_key(row), []).append(row)

    for identity, group in grouped.items():
        if len(group) == 1:
            continue
        fingerprints = {_row_fingerprint(r) for r in group}
        if len(fingerprints) > 1:
            problems.append(f"{side} duplicate identity {identity} with conflicting rows ({len(group)} rows)")
        else:
            problems.append(f"{side} duplicate identity {identity} ({len(group)} identical rows)")
    return problems, grouped


def _compare_cell(key: tuple, col: str, er: dict, orow: dict, *, abs_tol: float, rel_tol: float) -> str | None:
    in_e, in_o = col in er, col in orow
    if in_e != in_o:
        return f"{key} {col}: omitted vs present (engine key present={in_e}, oracle key present={in_o})"
    ev, ov = er[col], orow[col]
    if ev == ov:
        return None
    if isinstance(ev, (int, float)) or isinstance(ov, (int, float)):
        if ev is None or ov is None:
            if ev is None and ov is None:
                return None
            return f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
        if not _numeric_close(float(ev), float(ov), abs_tol=abs_tol, rel_tol=rel_tol):
            return f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
        return None
    if ev != ov:
        return f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
    return None


def _numeric_close(a: float, b: float, *, abs_tol: float, rel_tol: float) -> bool:
    if not _finite(a) or not _finite(b):
        return a is None and b is None
    return abs(float(a) - float(b)) <= abs_tol + rel_tol * max(abs(float(a)), abs(float(b)), 1.0)


def compare_rule_rows(
    engine_rows: list[dict],
    oracle_rows: list[dict],
    *,
    abs_tol: float = DEFAULT_ABS_TOL,
    rel_tol: float = DEFAULT_REL_TOL,
) -> list[str]:
    """Return human-readable mismatches (empty list = match)."""
    problems: list[str] = []
    eng_problems, eng = _validate_and_group(engine_rows, side="engine")
    ora_problems, ora = _validate_and_group(oracle_rows, side="oracle")
    problems.extend(eng_problems)
    problems.extend(ora_problems)
    if problems:
        return problems

    eng_keys, ora_keys = set(eng), set(ora)
    missing = sorted(ora_keys - eng_keys)
    extra = sorted(eng_keys - ora_keys)
    if missing:
        problems.append(f"missing rows: {missing[:5]}{'...' if len(missing) > 5 else ''}")
    if extra:
        problems.append(f"unexpected rows: {extra[:5]}{'...' if len(extra) > 5 else ''}")

    for key in sorted(eng_keys & ora_keys):
        ne, no = len(eng[key]), len(ora[key])
        if ne != 1 or no != 1:
            problems.append(f"{key}: row multiplicity engine={ne} oracle={no}")
            continue
        er, orow = eng[key][0], ora[key][0]
        for col in sorted(set(er) | set(orow)):
            msg = _compare_cell(key, col, er, orow, abs_tol=abs_tol, rel_tol=rel_tol)
            if msg:
                problems.append(msg)
    return problems
