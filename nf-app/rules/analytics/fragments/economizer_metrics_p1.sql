-- GENERATED COPY of sql/analytics/fragments/economizer_metrics_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
damper_scale AS (
  SELECT point_key, CASE WHEN MAX(value) > 1.0 THEN 100.0 ELSE 1.0 END AS div
  FROM win
  WHERE role = 'damper_position'
  GROUP BY point_key
)
