"""In-process DataFusion connection for ``analytics_leg`` (duckdb-like ``execute`` / ``executemany``)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Sequence

from open_fdd.parity.datafusion_dialect import prepare_datafusion_session, rewrite_rule_sql_for_datafusion
from open_fdd.parity.datafusion_helpers import register_fdd_helpers
from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion


def _prepare_sql(sql: str) -> str:
    return rewrite_rule_sql_for_datafusion(prepare_rule_sql_for_datafusion(sql))


def _sql_lit(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, datetime):
        ts = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return f"TIMESTAMP '{ts.isoformat().replace('T', ' ')}'"
    return "'" + str(val).replace("'", "''") + "'"


class _Result:
    def __init__(self, rows: list[tuple]):
        self._rows = rows

    def fetchall(self) -> list[tuple]:
        return self._rows


class DataFusionAnalyticsConn:
    """Minimal DB-API surface used by ``open_fdd.analytics.sql_*`` and ``analytics_leg``."""

    def __init__(self) -> None:
        from datafusion import SessionContext

        self._ctx = SessionContext()
        register_fdd_helpers(self._ctx)
        prepare_datafusion_session(self._ctx)

    def execute(self, sql: str) -> _Result:
        import pyarrow as pa

        sql = _prepare_sql(sql)
        batches = self._ctx.sql(sql).collect()
        if not batches:
            return _Result([])
        table = pa.Table.from_batches(batches).to_pandas()
        return _Result([tuple(row) for row in table.itertuples(index=False, name=None)])

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        for row in rows:
            idx = 0

            def _repl(_: re.Match[str]) -> str:
                nonlocal idx
                lit = _sql_lit(row[idx])
                idx += 1
                return lit

            self.execute(re.sub(r"\?", _repl, sql, count=len(row)))

    def insert_core_from_frames(self, points, samples) -> None:
        import pyarrow as pa

        self._ctx.register_record_batches(
            "_ofdd_points", [[pa.RecordBatch.from_pandas(points, preserve_index=False)]]
        )
        self._ctx.register_record_batches(
            "_ofdd_samples", [[pa.RecordBatch.from_pandas(samples, preserve_index=False)]]
        )
        self.execute("INSERT INTO fdd.point SELECT * FROM _ofdd_points")
        self.execute("INSERT INTO fdd.sample_store SELECT site_id, point_key, ts, value FROM _ofdd_samples")

    def close(self) -> None:
        self._ctx = None


def connect_analytics() -> DataFusionAnalyticsConn:
    return DataFusionAnalyticsConn()
