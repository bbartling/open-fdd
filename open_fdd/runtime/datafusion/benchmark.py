"""Cross-engine FDD benchmarks for the production DataFusion runtime (#1835)."""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

_PACK = Path(__file__).resolve().parents[2] / "data" / "pack-postgres.json"

from open_fdd.parity import generate
from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime
from open_fdd.runtime.datafusion.workloads import WORKLOADS, Workload


@dataclass
class EngineTiming:
    engine: str
    load_ms: float
    rules_ms: float
    rule_count: int
    error_count: int
    rss_peak_mb: float | None = None


def _run_datafusion(ds) -> EngineTiming:
    rt = DataFusionFddRuntime()
    t0 = time.perf_counter()
    rt.load_dataset(ds)
    load_ms = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    rt.run_fdd()
    rules_ms = (time.perf_counter() - t1) * 1000
    errs = rt.stats.get("errors") or {}
    mem = (rt.raw.get("memory") or {}).get("datafusion_rss_peak_mb")
    n_rules = len(rt._pack["rules"]) if rt._pack else 0
    rt.close()
    return EngineTiming("datafusion", round(load_ms, 1), round(rules_ms, 1), n_rules, len(errs), mem)


def _run_duckdb(ds) -> EngineTiming:
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter

    ad = DuckDBAdapter(pack_path=_PACK)
    t0 = time.perf_counter()
    ad.load(ds)
    load_ms = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    ad.run()
    rules_ms = (time.perf_counter() - t1) * 1000
    errs = ad.stats.get("errors") or {}
    mem = (ad.raw.get("memory") or {}).get("duckdb_rss_peak_mb")
    ad.close()
    return EngineTiming("duckdb-py", round(load_ms, 1), round(rules_ms, 1), 92, len(errs), mem)


_ENGINE_RUNNERS = {
    "datafusion": _run_datafusion,
    "duckdb-py": _run_duckdb,
}


def run_workload(
    workload: Workload,
    *,
    engines: Sequence[str] = ("datafusion", "duckdb-py"),
    seed: int = 0,
) -> dict[str, Any]:
    ds = generate(seed, workload.equips, workload.days, workload.profile)
    timings: list[dict] = []
    for eng in engines:
        runner = _ENGINE_RUNNERS.get(eng)
        if runner is None:
            raise ValueError(f"unknown engine {eng!r}; choices: {sorted(_ENGINE_RUNNERS)}")
        timings.append(asdict(runner(ds)))
    return {
        "workload": workload.wid,
        "label": workload.label,
        "equips": workload.equips,
        "days": workload.days,
        "profile": workload.profile,
        "approx_history_rows": workload.approx_history_rows,
        "engines": timings,
    }


def run_benchmark(
    workload_ids: Sequence[str],
    *,
    engines: Sequence[str] = ("datafusion", "duckdb-py"),
    seed: int = 0,
) -> dict[str, Any]:
    reports = []
    for wid in workload_ids:
        wl = WORKLOADS.get(wid)
        if wl is None:
            raise ValueError(f"unknown workload {wid!r}; choices: {sorted(WORKLOADS)}")
        reports.append(run_workload(wl, engines=engines, seed=seed))
    return {"contract": "open-fdd-datafusion-bench-1", "seed": seed, "reports": reports}


def write_report(report: dict[str, Any], path: Path) -> None:
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
