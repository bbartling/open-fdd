"""DataFusion analytics connection must not drop multi-batch results (#2098 CodeRabbit)."""
from __future__ import annotations

import pytest


def test_execute_concatenates_all_record_batches():
    pytest.importorskip("datafusion")
    from open_fdd.parity.datafusion_analytics_conn import DataFusionAnalyticsConn

    n = 10_000  # exceeds default DataFusion batch size (8192)
    conn = DataFusionAnalyticsConn()
    try:
        rows = conn.execute(f"SELECT * FROM generate_series(1, {n}) AS t(n)").fetchall()
    finally:
        conn.close()
    assert len(rows) == n
    assert rows[0] == (1,) and rows[-1] == (n,)
