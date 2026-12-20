"""DataFusion session for notebook analytics (DuckDB-rendered SQL on the SI core)."""
from __future__ import annotations

import re
from contextlib import contextmanager
from typing import Any, Iterator, Sequence


class _DFResult:
    def __init__(self, rows: list[tuple]):
        self._rows = rows

    def fetchall(self) -> list[tuple]:
        return self._rows


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(float(value)) if isinstance(value, float) else str(int(value))
    return "'" + str(value).replace("'", "''") + "'"


def adapt_duckdb_analytics_sql(sql: str) -> str:
    """DuckDB-rendered analytics templates use ``epoch_ms``; map to DataFusion builtins."""
    sql = sql.replace("epoch_ms(s.ts)", "CAST(EXTRACT(EPOCH FROM s.ts) * 1000 AS BIGINT)")
    sql = sql.replace("epoch_ms(", "CAST(EXTRACT(EPOCH FROM ")
    return sql


class DataFusionAnalyticsConn:
    """Minimal ``execute`` / ``executemany`` surface the analytics SQL runners expect."""

    def __init__(self, ctx: Any):
        self._ctx = ctx

    def execute(self, sql: str) -> _DFResult:
        from open_fdd.parity.analytics_datafusion_sql import prepare_analytics_sql_for_datafusion

        sql = prepare_analytics_sql_for_datafusion(adapt_duckdb_analytics_sql(sql.strip()))
        frame = self._ctx.sql(sql)
        try:
            data = frame.to_pydict()
        except Exception:
            frame.collect()
            return _DFResult([])
        if not data:
            return _DFResult([])
        cols = list(data.keys())
        n = len(data[cols[0]])
        return _DFResult([tuple(data[c][i] for c in cols) for i in range(n)])

    def executemany(self, sql: str, rows: Sequence[Sequence]) -> None:
        if not rows:
            return
        match = re.search(r"INSERT\s+INTO\s+(\S+)\s+VALUES\s*\(([^)]+)\)", sql, flags=re.I)
        if not match:
            raise NotImplementedError(f"unsupported executemany SQL: {sql[:120]}")
        table, placeholders = match.group(1), match.group(2)
        ncols = placeholders.count("?")
        chunks = []
        for row in rows:
            if len(row) != ncols:
                raise ValueError("row width mismatch")
            chunks.append("(" + ", ".join(_sql_literal(v) for v in row) + ")")
        self._ctx.sql(f"INSERT INTO {table} VALUES " + ", ".join(chunks)).collect()


def _register_core(ctx: Any, points: Sequence[dict], samples: Sequence[tuple]) -> None:
    import pyarrow as pa

    pt_cols = ["site_id", "point_key", "equipment_id", "role"]
    pt_rows = [(p["site_id"], p["point_key"], p.get("equipment_id"), p.get("role")) for p in points]
    if pt_rows:
        pt_batch = pa.RecordBatch.from_arrays(
            [pa.array([r[i] for r in pt_rows]) for i in range(4)],
            names=pt_cols,
        )
    else:
        pt_batch = pa.RecordBatch.from_arrays(
            [pa.array([], type=pa.string()) for _ in pt_cols],
            names=pt_cols,
        )
    ctx.register_record_batches("_fdd_point_batch", [[pt_batch]])

    sm_rows = list(samples)
    if sm_rows:
        sm_batch = pa.RecordBatch.from_arrays(
            [
                pa.array([r[0] for r in sm_rows]),
                pa.array([r[1] for r in sm_rows]),
                pa.array([int(r[2]) for r in sm_rows], type=pa.timestamp("ms", tz="UTC")),
                pa.array([float(r[3]) for r in sm_rows]),
            ],
            names=["site_id", "point_key", "ts", "value"],
        )
    else:
        sm_batch = pa.RecordBatch.from_arrays(
            [
                pa.array([], type=pa.string()),
                pa.array([], type=pa.string()),
                pa.array([], type=pa.timestamp("ms", tz="UTC")),
                pa.array([], type=pa.float64()),
            ],
            names=["site_id", "point_key", "ts", "value"],
        )
    ctx.register_record_batches("_fdd_sample_batch", [[sm_batch]])
    ctx.sql("CREATE SCHEMA IF NOT EXISTS fdd").collect()
    for stmt in (
        "CREATE TABLE fdd.point AS SELECT * FROM _fdd_point_batch",
        "CREATE TABLE fdd.sample_store AS SELECT * FROM _fdd_sample_batch",
        "CREATE VIEW fdd.input_sample AS SELECT site_id, point_key, ts, value "
        "FROM fdd.sample_store WHERE value IS NOT NULL",
    ):
        ctx.sql(stmt).collect()


@contextmanager
def analytics_connection(points: Sequence[dict], samples: Sequence[tuple]) -> Iterator[DataFusionAnalyticsConn]:
    from datafusion import SessionContext

    from open_fdd.parity.datafusion_dialect import prepare_datafusion_session

    ctx = SessionContext()
    prepare_datafusion_session(ctx)
    _register_core(ctx, points, samples)
    yield DataFusionAnalyticsConn(ctx)
