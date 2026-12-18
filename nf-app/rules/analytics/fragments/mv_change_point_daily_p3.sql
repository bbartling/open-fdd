-- GENERATED COPY of sql/analytics/fragments/mv_change_point_daily_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
ranked AS (
  SELECT point_key, equipment_id, role, day_ms, avg_val, n,
         LAG(avg_val) OVER (PARTITION BY point_key ORDER BY day_ms) AS prev_avg
  FROM daily
)
