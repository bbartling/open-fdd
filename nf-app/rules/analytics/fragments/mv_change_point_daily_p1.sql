-- GENERATED COPY of sql/analytics/fragments/mv_change_point_daily_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
win AS (
  SELECT point_key, equipment_id, role, value, t - (((t % 86400000) + 86400000) % 86400000) AS day_ms
  FROM src WHERE 1 = 1{window_filter}
)
