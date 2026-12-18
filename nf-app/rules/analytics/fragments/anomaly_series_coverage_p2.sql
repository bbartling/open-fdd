-- GENERATED COPY of sql/analytics/fragments/anomaly_series_coverage_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
win AS (
  SELECT point_key, value FROM src WHERE 1 = 1{window_filter}
),
agg AS (
  SELECT point_key, COUNT(*) AS n, AVG(value) AS avg_val, MIN(value) AS min_val, MAX(value) AS max_val
  FROM win GROUP BY point_key
)
