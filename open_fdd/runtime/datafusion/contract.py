"""Stable contract for the production DataFusion FDD runtime (#1835)."""
from __future__ import annotations

RUNTIME_CONTRACT_VERSION = "1.0.0-draft.1"

# Must match pyproject.toml ``datafusion`` / ``notebook`` extra pins.
PINNED_DATAFUSION = "55.0.0"

# Scratch relations from ``sql/fdd/input_contract.json`` + ``pack-postgres.json`` contract.
# Gate 0 ``fdd.rdf_*`` tables register the same way in a later #1835 slice (Parquet / Arrow).
SCRATCH_TABLES: tuple[str, ...] = (
    "history",
    "weather",
    "utility_interval",
    "utility_monthly",
    "sensor_history",
    "sweep_series",
    "input_point",
)

# Representative pilot rules: helpers, EXISTS decorrelation, dialect shims, economizer, sweep.
PILOT_RULE_IDS: tuple[str, ...] = (
    "FC1",
    "ECON-1",
    "SCHED-1",
    "SV-RANGE",
    "PID-HUNT-1",
    "VAV-4",
)

# Track B: repeated runs on identical synthetic input (same engine, no NF). Identity columns are exact;
# metric floats (e.g. AVG-ZONE-TEMP aggregates) allow ``METRIC_FP_REPEAT_ABS_TOL`` only for same-run drift checks.
METRIC_FP_REPEAT_ABS_TOL = 1e-9
