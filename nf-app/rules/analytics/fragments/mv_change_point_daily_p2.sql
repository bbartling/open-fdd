-- GENERATED COPY of sql/analytics/fragments/mv_change_point_daily_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
daily AS (
  SELECT point_key, equipment_id, role, day_ms, AVG(value) AS avg_val, COUNT(*) AS n
  FROM win
  GROUP BY point_key, equipment_id, role, day_ms
  HAVING COUNT(*) >= 6
)
