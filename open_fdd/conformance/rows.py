"""Row-wise comparison helpers for conformance oracles."""
from __future__ import annotations

from open_fdd.parity.policy import _finite

DEFAULT_ABS_TOL = 1e-4
DEFAULT_REL_TOL = 1e-6


def row_key(row: dict) -> tuple:
    return (row.get("equipment_id", ""), row.get("series_id", ""), row.get("sensor_role", ""))


def sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=row_key)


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
    eng = {row_key(r): r for r in sort_rows(engine_rows)}
    ora = {row_key(r): r for r in sort_rows(oracle_rows)}
    problems: list[str] = []
    if set(eng) != set(ora):
        missing = sorted(set(ora) - set(eng))
        extra = sorted(set(eng) - set(ora))
        if missing:
            problems.append(f"missing rows: {missing[:5]}{'...' if len(missing) > 5 else ''}")
        if extra:
            problems.append(f"unexpected rows: {extra[:5]}{'...' if len(extra) > 5 else ''}")
    for key in sorted(set(eng) & set(ora)):
        er, orow = eng[key], ora[key]
        for col in sorted(set(er) | set(orow)):
            ev, ov = er.get(col), orow.get(col)
            if ev == ov:
                continue
            if isinstance(ev, (int, float)) or isinstance(ov, (int, float)):
                if ev is None or ov is None:
                    if not (ev is None and ov is None):
                        problems.append(f"{key} {col}: engine {ev!r} vs oracle {ov!r}")
                    continue
                if not _numeric_close(float(ev), float(ov), abs_tol=abs_tol, rel_tol=rel_tol):
                    problems.append(f"{key} {col}: engine {ev!r} vs oracle {ov!r}")
            elif ev != ov:
                problems.append(f"{key} {col}: engine {ev!r} vs oracle {ov!r}")
    return problems
