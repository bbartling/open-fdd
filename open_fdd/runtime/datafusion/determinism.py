"""Repeated-run numerical stability checks for the production DataFusion runtime (#1835)."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from open_fdd.parity.metric_ids import METRIC_RULE_IDS, METRIC_SQL_VALUE_COLUMN
from open_fdd.runtime.datafusion.contract import METRIC_FP_REPEAT_ABS_TOL

# Identity / membership columns must match exactly across repeated runs (no tolerance).
EXACT_COLUMNS = frozenset(
    {
        "equipment_id",
        "series_id",
        "sensor_role",
        "status",
        "assessment",
        "timestamp_utc",
    }
)

METRIC_FLOAT_COLUMNS = frozenset(METRIC_SQL_VALUE_COLUMN.values()) | frozenset(
    {"min_zone_temp", "max_zone_temp", "fault_hours", "covered_hours", "active_hours", "fault_pct"}
)

FAULT_HOURS_REPEAT_ABS_TOL = 0.0


def _row_sort_key(row: dict) -> tuple:
    return (
        str(row.get("equipment_id") or ""),
        str(row.get("series_id") or ""),
        str(row.get("sensor_role") or ""),
    )


def _float_cols(row: dict) -> list[str]:
    return [
        k
        for k, v in row.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool) and k not in EXACT_COLUMNS
    ]


def _tol_for_column(col: str) -> float:
    if col in METRIC_SQL_VALUE_COLUMN.values() or col in ("min_zone_temp", "max_zone_temp", "comfort_pct"):
        return METRIC_FP_REPEAT_ABS_TOL
    if col == "fault_hours":
        return FAULT_HOURS_REPEAT_ABS_TOL
    if col in METRIC_FLOAT_COLUMNS:
        return METRIC_FP_REPEAT_ABS_TOL
    return 0.0


def _finite_pair_equal(va: Any, vb: Any) -> bool | None:
    """True if no drift check needed, False if hard failure, None to compare finite deltas."""
    if va is None and vb is None:
        return True
    if va is None or vb is None:
        return False
    fa, fb = float(va), float(vb)
    if not math.isfinite(fa) or not math.isfinite(fb):
        if math.isnan(fa) and math.isnan(fb):
            return True
        return False
    return None


@dataclass
class RuleRepeatDelta:
    rule_id: str
    max_abs_delta: float
    column: str
    run_pairs: int
    row_count: int
    tolerance_violations: list[str] = field(default_factory=list)


@dataclass
class RepeatRunReport:
    repeats: int
    rule_ids: list[str]
    dataset_key: str
    max_deltas: list[RuleRepeatDelta] = field(default_factory=list)
    identity_mismatches: list[str] = field(default_factory=list)
    execution_errors: list[str] = field(default_factory=list)
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "repeats": self.repeats,
            "dataset_key": self.dataset_key,
            "rule_ids": self.rule_ids,
            "ok": self.ok,
            "max_deltas": [
                {
                    "rule_id": d.rule_id,
                    "column": d.column,
                    "max_abs_delta": d.max_abs_delta,
                    "run_pairs": d.run_pairs,
                    "row_count": d.row_count,
                    "tolerance_violations": d.tolerance_violations,
                }
                for d in self.max_deltas
            ],
            "identity_mismatches": self.identity_mismatches,
            "execution_errors": self.execution_errors,
        }


def max_numeric_delta(rows_a: list[dict], rows_b: list[dict]) -> tuple[float, str]:
    """Return the largest abs finite float delta and its column (0.0, '' when identical)."""
    per_col = max_numeric_delta_by_column(rows_a, rows_b)
    if "row_count" in per_col and per_col["row_count"] == float("inf"):
        return float("inf"), "row_count"
    for col in EXACT_COLUMNS:
        if col in per_col and per_col[col] == float("inf"):
            return float("inf"), col
    best = 0.0
    best_col = ""
    for col, d in per_col.items():
        if d == float("inf"):
            return float("inf"), col
        if col in EXACT_COLUMNS:
            continue
        if d > best:
            best, best_col = d, col
    return best, best_col


def max_numeric_delta_by_column(rows_a: list[dict], rows_b: list[dict]) -> dict[str, float]:
    """Per-column maximum abs delta across aligned rows (``inf`` marks identity / nonfinite failure)."""
    a = sorted(rows_a, key=_row_sort_key)
    b = sorted(rows_b, key=_row_sort_key)
    if len(a) != len(b):
        return {"row_count": float("inf")}
    out: dict[str, float] = defaultdict(float)
    for ra, rb in zip(a, b, strict=True):
        for col in EXACT_COLUMNS:
            if col not in ra and col not in rb:
                continue
            if ra.get(col) != rb.get(col):
                out[col] = float("inf")
        for col in set(_float_cols(ra)) | set(_float_cols(rb)):
            eq = _finite_pair_equal(ra.get(col), rb.get(col))
            if eq is False:
                out[col] = float("inf")
                continue
            if eq is True:
                continue
            va, vb = ra.get(col), rb.get(col)
            fa, fb = float(va), float(vb)
            if not math.isfinite(fa) or not math.isfinite(fb):
                out[col] = float("inf")
                continue
            out[col] = max(out[col], abs(fa - fb))
    return dict(out)


def _tolerance_violations(per_col_max: dict[str, float]) -> list[str]:
    violations: list[str] = []
    for col, max_d in sorted(per_col_max.items()):
        if max_d == float("inf"):
            violations.append(f"{col}: non-identical or nonfinite values across repeats")
            continue
        tol = _tol_for_column(col)
        if max_d > tol:
            violations.append(f"{col}: max_abs_delta {max_d} > tol {tol}")
    return violations


def repeated_run_report(
    dataset,
    rule_ids: Sequence[str],
    *,
    repeats: int = 5,
    runtime_factory: Callable[[], Any] | None = None,
) -> RepeatRunReport:
    """Run the same rules ``repeats`` times on one in-memory dataset; record max numerical drift."""
    from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime

    factory = runtime_factory or DataFusionFddRuntime
    rule_list = list(rule_ids)
    runs: list[dict[str, list[dict]]] = []
    rep = RepeatRunReport(
        repeats=repeats,
        rule_ids=sorted(rule_list),
        dataset_key=dataset.key() if hasattr(dataset, "key") else "synthetic",
    )
    for run_idx in range(repeats):
        rt = factory()
        try:
            rt.load_dataset(dataset)
            out = rt.run_fdd(rule_list)
        finally:
            rt.close()
        errs = (getattr(rt, "stats", None) or {}).get("errors") or {}
        if errs:
            rep.execution_errors.extend(f"run {run_idx}: {k}: {v}" for k, v in sorted(errs.items()))
            rep.ok = False
        for rid in rule_list:
            if rid not in out:
                rep.identity_mismatches.append(f"{rid}: absent from run {run_idx} output (not an explicit empty list)")
                rep.ok = False
        runs.append(out)

    for rid in rule_list:
        if any(rid not in r for r in runs):
            continue
        base = runs[0][rid]
        per_col_max: dict[str, float] = defaultdict(float)
        pairs = 0
        for other in runs[1:]:
            pairs += 1
            for col, d in max_numeric_delta_by_column(base, other[rid]).items():
                per_col_max[col] = max(per_col_max[col], d)
        violations = _tolerance_violations(per_col_max)
        if violations:
            rep.ok = False
            for v in violations:
                rep.identity_mismatches.append(f"{rid}: {v}")
        display_col = ""
        display_max = 0.0
        for col, d in per_col_max.items():
            if col in EXACT_COLUMNS or d == float("inf"):
                continue
            if d >= display_max:
                display_max, display_col = d, col
        if display_col or violations:
            rep.max_deltas.append(
                RuleRepeatDelta(
                    rid,
                    display_max if math.isfinite(display_max) else -1.0,
                    display_col or "n/a",
                    pairs,
                    len(base),
                    violations,
                )
            )
    return rep


DEFAULT_REPEAT_RULE_IDS: tuple[str, ...] = tuple(sorted(METRIC_RULE_IDS | {"SV-RANGE", "FC1"}))
