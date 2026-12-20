"""Repeated-run numerical stability checks for the production DataFusion runtime (#1835)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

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

# Float outputs that may vary slightly between engines; repeated runs on one engine must stay within this band.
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
    return [k for k, v in row.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and k not in EXACT_COLUMNS]


def _tol_for_column(col: str) -> float:
    if col in METRIC_SQL_VALUE_COLUMN.values() or col in ("min_zone_temp", "max_zone_temp", "comfort_pct"):
        return METRIC_FP_REPEAT_ABS_TOL
    if col == "fault_hours":
        return FAULT_HOURS_REPEAT_ABS_TOL
    if col in METRIC_FLOAT_COLUMNS:
        return METRIC_FP_REPEAT_ABS_TOL
    return 0.0


@dataclass
class RuleRepeatDelta:
    rule_id: str
    max_abs_delta: float
    column: str
    run_pairs: int
    row_count: int


@dataclass
class RepeatRunReport:
    repeats: int
    rule_ids: list[str]
    dataset_key: str
    max_deltas: list[RuleRepeatDelta] = field(default_factory=list)
    identity_mismatches: list[str] = field(default_factory=list)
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
                }
                for d in self.max_deltas
            ],
            "identity_mismatches": self.identity_mismatches,
        }


def max_numeric_delta(rows_a: list[dict], rows_b: list[dict]) -> tuple[float, str]:
    """Return the largest abs float delta and the column name (0.0, '' when identical)."""
    a = sorted(rows_a, key=_row_sort_key)
    b = sorted(rows_b, key=_row_sort_key)
    if len(a) != len(b):
        return float("inf"), "row_count"
    best = 0.0
    best_col = ""
    for ra, rb in zip(a, b, strict=True):
        for col in EXACT_COLUMNS:
            if col not in ra and col not in rb:
                continue
            if ra.get(col) != rb.get(col):
                return float("inf"), col
        for col in set(_float_cols(ra)) | set(_float_cols(rb)):
            va, vb = ra.get(col), rb.get(col)
            if va is None and vb is None:
                continue
            if va is None or vb is None:
                return float("inf"), col
            delta = abs(float(va) - float(vb))
            if delta > best:
                best, best_col = delta, col
    return best, best_col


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
    runs: list[dict[str, list[dict]]] = []
    for _ in range(repeats):
        rt = factory()
        try:
            rt.load_dataset(dataset)
            runs.append(rt.run_fdd(list(rule_ids)))
        finally:
            rt.close()
    rep = RepeatRunReport(
        repeats=repeats,
        rule_ids=sorted(rule_ids),
        dataset_key=dataset.key() if hasattr(dataset, "key") else "synthetic",
    )
    for rid in rule_ids:
        base = runs[0].get(rid) or []
        max_d = 0.0
        max_col = ""
        pairs = 0
        for other in runs[1:]:
            pairs += 1
            d, col = max_numeric_delta(base, other.get(rid) or [])
            if d == float("inf"):
                rep.identity_mismatches.append(f"{rid}: {col} mismatch across repeats")
                rep.ok = False
            elif d > max_d:
                max_d, max_col = d, col
        tol = _tol_for_column(max_col) if max_col else 0.0
        if max_d > tol:
            rep.ok = False
        if max_col or max_d:
            rep.max_deltas.append(
                RuleRepeatDelta(rid, max_d if math.isfinite(max_d) else -1.0, max_col or "n/a", pairs, len(base))
            )
    return rep


DEFAULT_REPEAT_RULE_IDS: tuple[str, ...] = tuple(sorted(METRIC_RULE_IDS | {"SV-RANGE", "FC1"}))
