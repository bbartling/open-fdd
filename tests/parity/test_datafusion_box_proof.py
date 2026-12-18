"""Box plot DataFusion rewrite: NULL proof value and duplicate source rows."""
from __future__ import annotations

STATUS = "supply_fan_operating_status"
ZT = "zone_air_temperature"


def _tail_flagged(sql: str, projection: str) -> str:
    cut = sql.rfind("\nSELECT ")
    assert cut > 0, "outer SELECT not found"
    return sql[:cut] + f"\n{projection}"


def test_box_no_proof_samples_keep_null_not_forced_on():
    pytest = __import__("pytest")
    pytest.importorskip("datafusion")
    import duckdb
    from open_fdd.analytics.sql_box_plot import render_box_stats_sql
    from open_fdd.parity.datafusion_analytics_conn import DataFusionAnalyticsConn

    # Proof point exists on the carrier but has no samples; threshold -1 must not coerce NULL to 0 (keep=1).
    points = [
        {"site_id": "s", "point_key": "p-zt", "equipment_id": "e1", "role": ZT},
        {"site_id": "s", "point_key": "p-fan", "equipment_id": "e1", "role": STATUS},
    ]
    samples = [("s", "p-zt", 1_700_000_000_000, 22.0)]
    pmap = [("e1", "e1", 0)]
    kw = dict(
        site_id="s",
        equipment_ids=["e1"],
        roles=[ZT],
        proof_map=pmap,
        use_filter=True,
        threshold=-1.0,
    )
    duck = duckdb.connect()
    df = DataFusionAnalyticsConn()
    try:
        for conn, eng in ((duck, "duckdb"), (df, "datafusion")):
            from open_fdd.analytics.sql_anomaly import create_core, load_core

            create_core(conn, eng)
            load_core(conn, eng, points, samples)
        sql = render_box_stats_sql("duckdb", **kw)
        d_sql = render_box_stats_sql("datafusion", **kw)
        q = _tail_flagged(sql, "SELECT keep FROM flagged LIMIT 1")
        dq = _tail_flagged(d_sql, "SELECT keep FROM flagged LIMIT 1")
        duck_keep = duck.execute(q).fetchone()[0]
        df_keep = df.execute(dq).fetchall()[0][0]
    finally:
        duck.close()
        df.close()
    assert duck_keep == 0
    assert df_keep == duck_keep


def test_box_duplicate_source_rows_both_retained():
    pytest = __import__("pytest")
    pytest.importorskip("datafusion")
    import duckdb
    from open_fdd.analytics.sql_box_plot import render_box_stats_sql
    from open_fdd.parity.datafusion_analytics_conn import DataFusionAnalyticsConn

    points = [{"site_id": "s", "point_key": "p1", "equipment_id": "e1", "role": ZT}]
    t = 1_700_000_000_000
    samples = [("s", "p1", t, 0.05), ("s", "p1", t, 0.05)]
    duck = duckdb.connect()
    df = DataFusionAnalyticsConn()
    try:
        for conn, eng in ((duck, "duckdb"), (df, "datafusion")):
            from open_fdd.analytics.sql_anomaly import create_core, load_core

            create_core(conn, eng)
            load_core(conn, eng, points, samples)
        sql = render_box_stats_sql("duckdb", site_id="s", use_filter=False)
        d_sql = render_box_stats_sql("datafusion", site_id="s", use_filter=False)
        q = _tail_flagged(sql, "SELECT COUNT(*) FROM flagged WHERE keep = 1")
        dq = _tail_flagged(d_sql, "SELECT COUNT(*) FROM flagged WHERE keep = 1")
        duck_n = duck.execute(q).fetchone()[0]
        df_n = df.execute(dq).fetchall()[0][0]
    finally:
        duck.close()
        df.close()
    assert duck_n == 2 and df_n == 2
