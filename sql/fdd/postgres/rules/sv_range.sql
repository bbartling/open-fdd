-- SV-RANGE: sensor value outside the assessable role band while energized.
WITH {{> sv_sweep_through_valid}},
limits AS (
  SELECT valid.*, ({{SV_RANGE_LOW}}) AS low_limit, ({{SV_RANGE_HIGH}}) AS high_limit
  FROM valid
),
signals AS (
  SELECT limits.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE WHEN energized = 1 AND (value < low_limit OR value > high_limit)
      THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM limits
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
