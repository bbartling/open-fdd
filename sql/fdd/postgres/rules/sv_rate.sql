-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Sensor-series input and output are keyed by the bound point UUID, not the role.
WITH {{> sv_sweep_through_valid_rate}},
rates AS (
  SELECT valid.*,
    (epoch_seconds - previous_epoch) / 3600.0 AS dt_hours,
    ABS(value - previous_value) AS delta
  FROM valid
),
flagged AS (
  SELECT rates.*,
    CAST(CASE
      WHEN previous_epoch IS NULL OR epoch_seconds - previous_epoch > {{MAX_GAP_HOURS}} * 3600.0 THEN 0
      WHEN dt_hours IS NULL OR dt_hours <= 0.0 THEN 0
      WHEN delta / dt_hours > {{SV_RATE_THRESHOLD}} THEN 1
      ELSE 0
    END AS INT) AS over_rate
  FROM rates
),
lagged AS (
  SELECT flagged.*,
    COALESCE(LAG(over_rate) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) AS previous_over_rate
  FROM flagged
),
base AS (
  SELECT lagged.*,
    CAST(CASE WHEN over_rate = 1 AND previous_over_rate = 1 AND energized = 1 THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         WHEN next_epoch - epoch_seconds > {{MAX_GAP_HOURS}} * 3600.0 THEN 0.0
         ELSE next_epoch - epoch_seconds END AS held_seconds
  FROM lagged
),
streak_groups AS (
  SELECT base.*,
    COALESCE(LAG(raw_fault) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) AS previous_raw_fault
  FROM base
),
streaks AS (
  SELECT streak_groups.*,
    SUM(CASE WHEN (raw_fault = 1 AND previous_raw_fault = 0) OR raw_fault = 0
             THEN 1 ELSE 0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS streak_group
  FROM streak_groups
),
confirmed_rows AS (
  SELECT streaks.*,
    SUM(CASE WHEN raw_fault = 1 THEN held_seconds ELSE 0.0 END) OVER (
      PARTITION BY equipment_id, series_id, data_segment, streak_group
      ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING
    ) AS fault_streak_seconds
  FROM streaks
),
final AS (
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch,
    CASE WHEN raw_fault = 1 AND fault_streak_seconds >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed,
    held_seconds
  FROM confirmed_rows WHERE held_seconds > 0
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours
  FROM final
  GROUP BY equipment_id, series_id, sensor_role
)
{{> sv_sweep_per_sensor_select}}
