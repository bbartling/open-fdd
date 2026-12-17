capped AS (
  SELECT w.*, MAX(week_start_ms) OVER (PARTITION BY equipment_id, motor_family) AS last_week_ms
  FROM weekly w
)
