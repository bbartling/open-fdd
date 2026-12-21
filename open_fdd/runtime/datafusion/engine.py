"""Production DataFusion engine: unchanged Postgres pack SQL + adapter-only shims."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping, Sequence

from open_fdd.parity.datafusion_adapter import DataFusionAdapter
from open_fdd.parity.datafusion_dialect import rewrite_rule_sql_for_datafusion
from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion
from open_fdd.parity.duckdb_adapter import PACK_PG_PATH, _peak_rss_mb
from open_fdd.parity.history_dedup import dedup_select_sql, dedup_sensor_select_sql
from open_fdd.runtime.datafusion.contract import SCRATCH_TABLES
from open_fdd.runtime.datafusion.session import prepare_runtime_context


class DataFusionFddRuntime:
    """Run the shipped SQL pack in-process with Apache DataFusion (#1835).

    Pack bytes are unchanged; ``prepare_rule_sql_for_datafusion`` and ``fdd.*`` UDFs mirror the parity adapter.
    """

    def __init__(self, pack_path: Path | None = None):
        self.pack_path = Path(pack_path) if pack_path else PACK_PG_PATH
        self._pack: dict | None = None
        self._ctx = None
        self._dataset_adapter: DataFusionAdapter | None = None
        self.stats: dict = {}
        self.raw: dict = {}

    def load_dataset(self, dataset) -> None:
        """Load a parity :class:`open_fdd.parity.Dataset` (synthetic or converted frames)."""
        self.close()
        ad = DataFusionAdapter(pack_path=self.pack_path)
        ad.load(dataset)
        self._dataset_adapter = ad
        self._pack = ad._pack
        self._ctx = ad._ctx

    def load_parquet_tables(self, tables: Mapping[str, Path | str]) -> None:
        """Register Parquet inputs as scratch tables (pilot: one file per contract table name)."""
        from datafusion import SessionContext

        self.close()
        self._pack = json.loads(self.pack_path.read_text(encoding="utf-8"))
        self._ctx = SessionContext()
        prepare_runtime_context(self._ctx)
        spec = {t: [dict(c) for c in cols] for t, cols in self._pack["contract"].items()}
        for name, path in tables.items():
            if name not in SCRATCH_TABLES:
                raise ValueError(f"unknown scratch table {name!r}; allowed: {SCRATCH_TABLES}")
            p = Path(path)
            if not p.is_file():
                raise FileNotFoundError(f"Parquet for {name!r} not found: {p}")
            pq = str(p.resolve())
            if name == "history":
                self._ctx.register_parquet("_history_raw", pq)
                select_sql = dedup_select_sql(spec["history"], source="_history_raw")
                self._ctx.sql(f"CREATE OR REPLACE VIEW history AS {select_sql}").collect()
            elif name == "sensor_history":
                self._ctx.register_parquet("_sensor_history_raw", pq)
                select_sql = dedup_sensor_select_sql(spec["sensor_history"], source="_sensor_history_raw")
                self._ctx.sql(f"CREATE OR REPLACE VIEW sensor_history AS {select_sql}").collect()
            else:
                self._ctx.register_parquet(name, pq)
        self.stats = {"parquet_tables": sorted(tables.keys())}

    def run_fdd(self, rule_ids: Sequence[str] | None = None, *, rule_sql: dict | None = None) -> dict[str, list[dict]]:
        """Execute fault rules; returns ``{rule_id: [row dicts]}`` in the pack output shape."""
        if self._dataset_adapter is not None:
            return self._dataset_adapter.run(rule_ids, rule_sql=rule_sql)
        if self._ctx is None or self._pack is None:
            raise RuntimeError("load_dataset() or load_parquet_tables() before run_fdd()")
        return self._run_in_ctx(rule_ids, rule_sql)

    def _run_in_ctx(
        self, rule_ids: Sequence[str] | None, rule_sql: dict | None
    ) -> dict[str, list[dict]]:
        import time

        import pyarrow as pa

        target_ids = list(rule_ids) if rule_ids else list(self._pack["rules"].keys())
        results: dict[str, list[dict]] = {}
        errors: dict[str, str] = {}
        rule_ms: dict[str, float] = {}
        t0 = time.perf_counter()
        for rid in target_ids:
            sql = (rule_sql or {}).get(rid) or self._pack["rules"][rid]["sql"]
            t_rule = time.perf_counter()
            try:
                sql = prepare_rule_sql_for_datafusion(sql)
                sql = rewrite_rule_sql_for_datafusion(sql)
                batches = self._ctx.sql(sql).collect()
                if not batches:
                    results[rid] = []
                else:
                    data = pa.Table.from_batches(batches).to_pydict()
                    columns = list(data.keys())
                    n = len(data[columns[0]]) if columns else 0
                    rows = []
                    for i in range(n):
                        rows.append({c: data[c][i] for c in columns})
                    results[rid] = rows
            except Exception as exc:
                errors[f"datafusion {rid}"] = str(exc)
                results[rid] = []
            rule_ms[rid] = round((time.perf_counter() - t_rule) * 1000, 2)
        rules_ms = int((time.perf_counter() - t0) * 1000)
        self.raw = {
            "errors": errors,
            "timing": {"datafusion_rules_ms": rules_ms},
            "memory": {"datafusion_rss_peak_mb": _peak_rss_mb()},
        }
        self.stats = {**self.stats, "errors": errors, "rule_ms": rule_ms, **self.raw}
        return results

    def prove_pack_executes(self) -> list[str]:
        """Return rule ids that failed to plan/execute (empty list means 92/92 statements ran)."""
        from open_fdd.parity import generate

        ds = generate(0, 1, 1, "basic")
        ds.history.clear()
        ds.weather.clear()
        ds.utility_interval.clear()
        ds.utility_monthly.clear()
        ds.sweep_series.clear()
        self.load_dataset(ds)
        out = self.run_fdd()
        errs = self.stats.get("errors") or {}
        missing = set(self._pack["rules"]) - set(out)
        failed = sorted(missing | {k.split()[-1] for k in errs if k.startswith("datafusion ")})
        return failed

    def close(self) -> None:
        if self._dataset_adapter is not None:
            self._dataset_adapter.close()
        self._dataset_adapter = None
        self._ctx = None
        self._pack = None
