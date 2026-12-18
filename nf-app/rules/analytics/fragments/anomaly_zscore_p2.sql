-- GENERATED COPY of sql/analytics/fragments/anomaly_zscore_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
win AS (
  SELECT point_key, equipment_id, role, ts, value, v,
         COUNT(v) OVER w AS n,
         SUM(v) OVER w AS s1,
         SUM(v * v) OVER w AS s2,
         MIN(v) OVER w AS vmin,
         MAX(v) OVER w AS vmax
  FROM centered
  WINDOW w AS (PARTITION BY point_key ORDER BY ts ROWS BETWEEN {window_minus_1} PRECEDING AND CURRENT ROW)
)
