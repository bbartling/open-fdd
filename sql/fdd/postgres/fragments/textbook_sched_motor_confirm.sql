-- SCHED-MOTOR assessed confirm rollup ({{> textbook_sched_motor_confirm}}).
final AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CASE WHEN assessed = 1 THEN held_seconds ELSE 0.0 END AS held_seconds,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
)
SELECT
  equipment_id,
  CASE
    WHEN SUM(held_seconds) = 0.0 THEN NULL
    ELSE SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0
  END AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;
