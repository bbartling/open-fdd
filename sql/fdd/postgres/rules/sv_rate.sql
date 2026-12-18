-- SV-RATE: |delta|/dt > threshold for two consecutive over-rate samples.
-- confirm_seconds (CONFIRM_SECONDS); only the current sample must be energized.
WITH {{> sv_sweep_through_valid}},
rates AS (
  SELECT valid.*, (epoch_seconds - previous_epoch) / 3600.0 AS dt_hours, ABS(value - previous_value) AS delta FROM valid
),
flagged AS (
  SELECT rates.*, CAST(CASE WHEN previous_epoch IS NULL OR epoch_seconds - previous_epoch > {{MAX_GAP_HOURS}} * 3600.0 THEN 0
    WHEN dt_hours IS NULL OR dt_hours <= 0.0 THEN 0 WHEN delta / dt_hours > {{SV_RATE_THRESHOLD}} THEN 1 ELSE 0 END AS INT) AS over_rate FROM rates
),
signals AS (
  SELECT flagged.*,
    CAST(CASE WHEN over_rate = 1 AND COALESCE(LAG(over_rate) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), 0) = 1
      AND energized = 1 THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
      WHEN next_epoch - epoch_seconds > {{MAX_GAP_HOURS}} * 3600.0 THEN 0.0 ELSE next_epoch - epoch_seconds END AS dt_seconds
  FROM flagged
),
{{> sv_sweep_rate_streak_scored}}
{{> sv_sweep_per_sensor_select}}
