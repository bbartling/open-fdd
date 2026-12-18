"""DataFusion analytics leg uses integer epoch milliseconds (no float drift)."""
from __future__ import annotations

import pandas as pd


def test_ts_ms_expression_returns_subsecond_milliseconds():
    pytest = __import__("pytest")
    pytest.importorskip("datafusion")
    from datafusion import SessionContext
    import pyarrow as pa

    from open_fdd.analytics.sql_runtime import TS_MS

    ms = 1767571200002
    batch = pa.RecordBatch.from_pydict({"ts": [pd.to_datetime(ms, unit="ms", utc=True)]})
    ctx = SessionContext()
    ctx.register_record_batches("fdd_sample", [[batch]])
    expr = TS_MS["datafusion"].replace("s.ts", "ts")
    got = ctx.sql(f"SELECT {expr} AS ms FROM fdd_sample").collect()[0].column("ms").to_pylist()[0]
    assert got == ms
