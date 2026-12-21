"""Row-wise comparison helpers for conformance oracles."""
from __future__ import annotations

import json
from numbers import Real

from open_fdd.parity.policy import _finite

DEFAULT_ABS_TOL = 1e-4
DEFAULT_REL_TOL = 1e-6

REQUIRED_ROW_KEYS = ("equipment_id",)
OPTIONAL_IDENTITY_KEYS = ("series_id", "sensor_role")


def _identity_slot(row: dict, field: str) -> tuple[int, str]:
    """Total-order identity segment: omitted (0) < null (1) < str value (2)."""
    if field not in row:
        return (0, "")
    val = row[field]
    if val is None:
        return (1, "")
    return (2, str(val))


def row_key(row: dict) -> tuple:
    return (
        row["equipment_id"],
        _identity_slot(row, "series_id"),
        _identity_slot(row, "sensor_role"),
    )


def sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=row_key)


def _row_fingerprint(row: dict) -> str:
    return json.dumps(row, sort_keys=True, default=str)


def _validate_row_shape(row: dict, *, side: str, idx: int) -> list[str]:
    problems: list[str] = []
    if not isinstance(row, dict):
        return [f"{side}[{idx}]: expected dict row"]
    for key in REQUIRED_ROW_KEYS:
        if key not in row:
            problems.append(f"{side}[{idx}]: required column {key!r} omitted")
        elif row[key] in (None, ""):
            problems.append(f"{side}[{idx}]: required column {key!r} empty")
        elif not isinstance(row[key], str):
            problems.append(
                f"{side}[{idx}]: required column {key!r} must be str, got {type(row[key]).__name__}"
            )
    for key in OPTIONAL_IDENTITY_KEYS:
        if key not in row:
            continue
        val = row[key]
        if val is None:
            continue
        if not isinstance(val, str):
            problems.append(f"{side}[{idx}]: {key} must be str or null, got {type(val).__name__}")
        elif val == "":
            problems.append(f"{side}[{idx}]: {key} must not be empty string (omit key or use null)")
    return problems


def _validate_and_group(rows: list[dict], *, side: str) -> tuple[list[str], dict[tuple, list[dict]]]:
    """Check required keys, multiplicity, and group without silently collapsing duplicates."""
    problems: list[str] = []
    grouped: dict[tuple, list[dict]] = {}
    for idx, row in enumerate(rows):
        shape = _validate_row_shape(row, side=side, idx=idx)
        if shape:
            problems.extend(shape)
            continue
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


def _numeric_close(a: float, b: float, *, abs_tol: float, rel_tol: float) -> bool:
    if not _finite(a) or not _finite(b):
        return a is None and b is None
    return abs(float(a) - float(b)) <= abs_tol + rel_tol * max(abs(float(a)), abs(float(b)), 1.0)


def _compare_cell(key: tuple, col: str, er: dict, orow: dict, *, abs_tol: float, rel_tol: float) -> str | None:
    in_e, in_o = col in er, col in orow
    if in_e != in_o:
        return f"{key} {col}: omitted vs present (engine key present={in_e}, oracle key present={in_o})"
    ev, ov = er[col], orow[col]
    if ev is ov:
        return None
    if type(ev) is not type(ov):
        # int/float are comparable; bool is not interchangeable with numbers.
        if isinstance(ev, bool) or isinstance(ov, bool):
            return f"{key} {col}: type mismatch engine {type(ev).__name__} vs oracle {type(ov).__name__}"
        if isinstance(ev, Real) and isinstance(ov, Real) and not isinstance(ev, bool) and not isinstance(ov, bool):
            pass
        else:
            return f"{key} {col}: type mismatch engine {type(ev).__name__} vs oracle {type(ov).__name__}"
    if isinstance(ev, bool):
        return None if ev == ov else f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
    if isinstance(ev, Real) and not isinstance(ev, bool):
        if ev is None or ov is None:
            return f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
        try:
            close = _numeric_close(float(ev), float(ov), abs_tol=abs_tol, rel_tol=rel_tol)
        except (TypeError, ValueError, OverflowError):
            return f"{key} {col}: non-numeric value engine {ev!r} vs oracle {ov!r}"
        if not close:
            return f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
        return None
    if ev != ov:
        return f"{key} {col}: engine {ev!r} vs oracle {ov!r}"
    return None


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
