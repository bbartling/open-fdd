-- SV-RATE confirm streak through scored ({{> sv_sweep_rate_streak_scored}}). Expects signals with raw_fault, dt_seconds.
lagged AS (
  SELECT signals.*,
    COALESCE(LAG(raw_fault) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) AS previous_raw_fault
  FROM signals
),
streak_groups AS (
  SELECT lagged.*,
    SUM(CASE WHEN (raw_fault = 1 AND previous_raw_fault = 0) OR raw_fault = 0
             THEN 1 ELSE 0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS streak_group
  FROM lagged
),
streaks AS (
  SELECT streak_groups.*,
    SUM(CASE WHEN raw_fault = 1 THEN dt_seconds ELSE 0.0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment, streak_group
      ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS fault_streak_seconds
  FROM streak_groups
),
confirmed_rows AS (
  SELECT streaks.*,
    CASE WHEN raw_fault = 1 AND fault_streak_seconds >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed,
    dt_seconds AS held_seconds
  FROM streaks
),
final AS (
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch, confirmed, held_seconds
  FROM confirmed_rows WHERE held_seconds > 0
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours
  FROM final
  GROUP BY equipment_id, series_id, sensor_role
)
