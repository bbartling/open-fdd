"""Three-engine parity coverage counters (#1835 slice D)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

_PACK = Path(__file__).resolve().parents[1] / "data" / "pack-postgres.json"
_ANALYTICS_DIR = Path(__file__).resolve().parents[2] / "sql" / "analytics"

FAULT_RULE_COUNT = 92
ANALYTICS_QUERY_COUNT = 22


def fault_rule_ids() -> list[str]:
    pack = json.loads(_PACK.read_text(encoding="utf-8"))
    return sorted(pack["rules"].keys())


def analytics_query_names() -> list[str]:
    if not _ANALYTICS_DIR.is_dir():
        return []
    return sorted(p.stem for p in _ANALYTICS_DIR.glob("*.sql"))


@dataclass(frozen=True)
class CoverageCounts:
    rules_executed: int
    rules_total: int
    rules_parity: int
    analytics_executed: int
    analytics_total: int
    analytics_parity: int

    def rules_line(self) -> str:
        return f"{self.rules_parity}/{self.rules_total} rules (executed {self.rules_executed}/{self.rules_total})"

    def analytics_line(self) -> str:
        return (
            f"{self.analytics_parity}/{self.analytics_total} analytics "
            f"(executed {self.analytics_executed}/{self.analytics_total})"
        )

    def summary_markdown(self) -> str:
        return (
            f"**Parity coverage (pandas == DuckDB == DataFusion):** "
            f"{self.rules_line()}; {self.analytics_line()}."
        )


def coverage_from_inventory(
    *,
    rules_executed: int,
    rules_parity_compared: int,
    analytics_executed: int,
    analytics_parity: int,
) -> CoverageCounts:
    """Build N/M counters from pytest inventory or stress JSON (wired in three-engine CI)."""
    return CoverageCounts(
        rules_executed=rules_executed,
        rules_total=FAULT_RULE_COUNT,
        rules_parity=rules_parity_compared,
        analytics_executed=analytics_executed,
        analytics_total=ANALYTICS_QUERY_COUNT,
        analytics_parity=analytics_parity,
    )
