"""executemany must not interpret backslashes in string literals as regex escapes."""
from __future__ import annotations


def test_executemany_preserves_literal_backslash_n():
    pytest = __import__("pytest")
    pytest.importorskip("datafusion")
    from open_fdd.parity.datafusion_analytics_conn import DataFusionAnalyticsConn

    conn = DataFusionAnalyticsConn()
    try:
        conn.execute("CREATE TABLE t (site_id TEXT, point_key TEXT, ts TIMESTAMP, value DOUBLE)")
        conn.executemany(
            "INSERT INTO t VALUES (?, ?, TIMESTAMP '2026-01-01 00:00:00', ?)",
            [("s", r"line\nbreak", 1.0)],
        )
        got = conn.execute("SELECT point_key FROM t").fetchall()
    finally:
        conn.close()
    assert got == [(r"line\nbreak",)]
