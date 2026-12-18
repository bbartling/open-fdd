-- SV-RANGE: sensor value outside the assessable role band while energized.
WITH {{> sv_sweep_through_valid}},
signals AS (
  SELECT valid.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE WHEN ((energized = 1 AND ({{SV_RANGE_BANDS}}))) THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM valid
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
