-- GENERATED COPY of sql/analytics/fragments/mwr_weekly_capped.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
capped AS (
  SELECT w.*, MAX(week_start_ms) OVER (PARTITION BY equipment_id, motor_family) AS last_week_ms
  FROM weekly w
)
