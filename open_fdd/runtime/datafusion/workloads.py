"""Benchmark workload catalog for the production DataFusion runtime (#1835)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Workload:
    wid: str
    equips: int
    days: int
    profile: str
    label: str

    @property
    def approx_history_rows(self) -> int:
        # 288 five-minute rows per day per equipment (parity generator cadence).
        return self.equips * self.days * 288


WORKLOADS: dict[str, Workload] = {
    "W1": Workload("W1", 2, 3, "basic", "2x3 basic (smoke)"),
    "W2": Workload("W2", 8, 7, "basic", "8x7 basic (PR parity tier)"),
    "W3": Workload("W3", 16, 28, "basic", "16x28 basic (bench tier)"),
    "W4": Workload("W4", 32, 28, "basic", "32x28 basic (weekly bench)"),
    "W5": Workload("W5", 16, 7, "edge", "16x7 edge (stress)"),
    "W6": Workload("W6", 8, 7, "edge", "8x7 edge (nightly tier)"),
    "W7": Workload("W7", 32, 28, "edge", "32x28 edge (large stress)"),
}

DEFAULT_BENCH_WORKLOADS: tuple[str, ...] = ("W1", "W2", "W3")
