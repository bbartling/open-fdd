-- Shared SV sweep confirmation streak through scored aggregates ({{> sv_sweep_streak_scored}}).
-- Requires a prior signals CTE with raw_fault, dt_seconds, data_segment, etc.
segments AS (
  SELECT signals.*,
    CASE WHEN dt_seconds <= 0 THEN 0.0
         WHEN dt_seconds < {{MAX_SILENCE_SECONDS}} THEN dt_seconds
         ELSE {{MAX_SILENCE_SECONDS}} END AS normal_seconds,
    CASE WHEN dt_seconds > {{MAX_SILENCE_SECONDS}}
         THEN dt_seconds - {{MAX_SILENCE_SECONDS}} ELSE 0.0 END AS silence_seconds
  FROM signals
),
lagged AS (
  SELECT segments.*,
    COALESCE(LAG(raw_fault) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) AS previous_raw_fault
  FROM segments
),
streak_groups AS (
  SELECT segments.*,
    SUM(CASE WHEN (raw_fault = 1 AND previous_raw_fault = 0) OR raw_fault = 0
             THEN 1 ELSE 0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS streak_group
  FROM lagged segments
),
streaks AS (
  SELECT streak_groups.*,
    SUM(CASE WHEN raw_fault = 1 THEN normal_seconds ELSE 0.0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment, streak_group
      ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS fault_streak_seconds
  FROM streak_groups
),
confirmed_rows AS (
  SELECT streaks.*,
    CASE WHEN raw_fault = 1 AND fault_streak_seconds >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS normal_confirmed
  FROM streaks
),
final AS (
  -- #1673: time beyond MAX_SILENCE_SECONDS of a gap is unknown here (not covered, not a fault); SV-STALE scores gaps.
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch,
    normal_confirmed AS confirmed, normal_seconds AS held_seconds
  FROM confirmed_rows WHERE normal_seconds > 0
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours
  FROM final
  GROUP BY equipment_id, series_id, sensor_role
)
