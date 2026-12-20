"""Production Apache DataFusion FDD runtime (#1835)."""

from open_fdd.runtime.datafusion.contract import (
    PILOT_RULE_IDS,
    PINNED_DATAFUSION,
    RUNTIME_CONTRACT_VERSION,
    SCRATCH_TABLES,
)
from open_fdd.runtime.datafusion.determinism import (
    DEFAULT_REPEAT_RULE_IDS,
    RepeatRunReport,
    repeated_run_report,
)
from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime

__all__ = [
    "DataFusionFddRuntime",
    "RUNTIME_CONTRACT_VERSION",
    "PINNED_DATAFUSION",
    "SCRATCH_TABLES",
    "PILOT_RULE_IDS",
    "DEFAULT_REPEAT_RULE_IDS",
    "RepeatRunReport",
    "repeated_run_report",
]
