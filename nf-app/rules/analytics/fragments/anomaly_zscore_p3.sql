-- GENERATED COPY of sql/analytics/fragments/anomaly_zscore_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
scored AS (
  SELECT point_key, equipment_id, role, ts, value,
         v - s1 / n AS dev,
         CASE WHEN n = {window} AND vmax > vmin THEN (s2 - s1 * s1 / n) / (n - 1) END AS var
  FROM win
)
