"""DataFusion engine adapter for parity (implements :class:`open_fdd.parity.EngineAdapter`).

Runs the rendered PostgreSQL rule pack with :func:`open_fdd.parity.datafusion_helpers.register_fdd_helpers`
so pack SQL text stays unchanged. Requires the ``datafusion`` optional extra.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Sequence

from open_fdd.parity.datafusion_dialect import prepare_datafusion_session, rewrite_rule_sql_for_datafusion
from open_fdd.parity.datafusion_helpers import register_fdd_helpers
from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion
from open_fdd.parity.duckdb_adapter import PACK_PG_PATH, _cell_value, _peak_rss_mb, _table_columns
from open_fdd.parity.history_align import align_select_sql
from open_fdd.parity.history_dedup import (
    dedup_select_sql,
    dedup_sensor_select_sql,
    parity_prepared_history,
)

HELPER_DEPENDENT_RULE_IDS: tuple[str, ...] = (
    "SCHED-1",
    "SCHED-MOTOR-OFFHRS",
    "SV-FLATLINE",
    "SV-RANGE",
    "SV-RATE",
    "SV-SPIKE",
    "SV-STALE",
    "VAV-1",
    "VAV-2",
    "ZONE-CO2-HI",
    "ZONE-RH",
    "ZONE-TEMP-SP",
)


def _arrow_type(col: dict) -> Any:
    import pyarrow as pa

    if col["type"] == "double":
        return pa.float64()
    if col["type"] == "text":
        return pa.string()
    if col["type"] == "timestamp":
        return pa.timestamp("us", tz="UTC")
    raise ValueError(col["type"])


def _rows_to_batch(spec: list[dict], rows: list[dict]) -> Any:
    import pyarrow as pa

    if not rows:
        return pa.RecordBatch.from_arrays(
            [pa.array([], type=_arrow_type(c)) for c in spec],
            names=[c["name"] for c in spec],
        )
    columns = []
    for c in spec:
        columns.append([_cell_value(row, c) for row in rows])
    arrays = []
    for c, col_vals in zip(spec, columns, strict=True):
        arrays.append(pa.array(col_vals, type=_arrow_type(c)))
    return pa.RecordBatch.from_arrays(arrays, names=[c["name"] for c in spec])


def _pydict_to_rows(columns: Sequence[str], data: dict[str, list]) -> list[dict]:
    if not columns:
        return []
    n = len(data[columns[0]])
    out: list[dict] = []
    for i in range(n):
        rec = {}
        for c in columns:
            val = data[c][i]
            if isinstance(val, float) and math.isnan(val):
                val = None
            rec[c] = val
        out.append(rec)
    return out


def register_aligned_history(ctx, spec: list[dict], raw_name: str) -> None:
    """``history`` = ``raw_name`` with duplicates collapsed and every role on the equipment's clock (held in memory once)."""
    ctx.sql(f"CREATE OR REPLACE VIEW _history_unique AS {dedup_select_sql(spec, source=raw_name)}").collect()
    frame = ctx.sql(align_select_sql(spec, source="_history_unique", materialized=False))
    schema = frame.schema()
    batches = frame.collect()
    if not batches:
        import pyarrow as pa

        batches = [pa.RecordBatch.from_pylist([], schema=schema)]
    ctx.register_record_batches("history", [batches])


class DataFusionAdapter:
    """Runs the PostgreSQL rule pack in DataFusion with ``fdd.*`` UDFs registered."""

    name = "datafusion"

    def __init__(self, pack_path: Path | None = None):
        self.pack_path = Path(pack_path) if pack_path else PACK_PG_PATH
        self._ctx = None
        self._pack: dict | None = None
        self.stats: dict = {}
        self.raw: dict = {}
        self._load_ms: int = 0

    def load(self, dataset) -> None:
        from datafusion import SessionContext

        self.close()
        self._pack = json.loads(self.pack_path.read_text(encoding="utf-8"))
        from open_fdd.parity.datafusion_dialect import prepare_datafusion_session

        self._ctx = SessionContext()
        prepare_datafusion_session(self._ctx)
        register_fdd_helpers(self._ctx)
        prepare_datafusion_session(self._ctx)

        t0 = time.time()
        cols = _table_columns(self._pack, dataset)
        history = parity_prepared_history(dataset.history)
        input_map = {
            "history": history,
            "weather": dataset.weather,
            "sensor_history": dataset.sensor_history,
            "sweep_series": getattr(dataset, "sweep_series", []),
            "utility_interval": dataset.utility_interval,
            "utility_monthly": dataset.utility_monthly,
            "input_point": getattr(dataset, "input_point", None) or [],
        }
        for table, spec in cols.items():
            rows = input_map.get(table) or []
            if table == "history" and rows:
                raw_name = "_history_raw"
                batch = _rows_to_batch(spec, rows)
                self._ctx.register_record_batches(raw_name, [[batch]])
                register_aligned_history(self._ctx, spec, raw_name)
                continue
            if table == "sensor_history" and rows:
                raw_name = "_sensor_history_raw"
                batch = _rows_to_batch(spec, rows)
                self._ctx.register_record_batches(raw_name, [[batch]])
                select_sql = dedup_sensor_select_sql(spec, source=raw_name)
                self._ctx.sql(f"CREATE OR REPLACE VIEW {table} AS {select_sql}").collect()
                continue
            batch = _rows_to_batch(spec, rows)
            self._ctx.register_record_batches(table, [[batch]])
        self._load_ms = int((time.time() - t0) * 1000)

    def run(self, rule_ids: Sequence[str] | None = None, rule_sql: dict | None = None) -> dict[str, list[dict]]:
        if self._ctx is None or self._pack is None:
            raise RuntimeError("load(dataset) before run()")
        target_ids = list(rule_ids) if rule_ids else list(self._pack["rules"].keys())
        results: dict[str, list[dict]] = {}
        errors: dict[str, str] = {}
        rule_ms: dict[str, float] = {}
        t0 = time.time()
        for rid in target_ids:
            sql = (rule_sql or {}).get(rid) or self._pack["rules"][rid]["sql"]
            t_rule = time.perf_counter()
            try:
                sql = prepare_rule_sql_for_datafusion(sql)
                sql = rewrite_rule_sql_for_datafusion(sql)
                import pyarrow as pa

                batches = self._ctx.sql(sql).collect()
                if not batches:
                    results[rid] = []
                else:
                    data = pa.Table.from_batches(batches).to_pydict()
                    columns = list(data.keys())
                    results[rid] = _pydict_to_rows(columns, data)
            except Exception as exc:
                errors[f"datafusion {rid}"] = str(exc)
                results[rid] = []
            rule_ms[rid] = round((time.perf_counter() - t_rule) * 1000, 2)
        rules_ms = int((time.time() - t0) * 1000)
        self.raw = {
            "results": {"datafusion": results},
            "errors": errors,
            "timing": {"datafusion_load_ms": self._load_ms, "datafusion_rules_ms": rules_ms},
            "memory": {"datafusion_rss_peak_mb": _peak_rss_mb()},
        }
        self.stats = {
            "wall_s": (self._load_ms + rules_ms) / 1000.0,
            "timing": self.raw["timing"],
            "memory": self.raw["memory"],
            "errors": errors,
            "rule_ms": rule_ms,
        }
        return results

    def close(self) -> None:
        self._ctx = None
        self._pack = None
