-- GENERATED COPY of sql/analytics/fragments/motor_weekly_runtime_skipped_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
windowed AS (
  SELECT point_key, equipment_id, role
  FROM src
  WHERE 1 = 1{window_filter}
)
