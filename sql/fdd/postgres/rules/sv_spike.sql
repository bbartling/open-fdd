WITH {{> sv_sweep_through_valid}},
windowed AS (
  SELECT valid.*
  FROM valid
),
signals AS (
  SELECT windowed.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE WHEN ((({{REQUIRE_RUN_PROOF}} < 0.5 OR (energized = 1 AND coverage_pct >= {{MINIMUM_ACTIVE_COVERAGE_PCT}})) AND ({{SV_SPIKE_BANDS}}))) THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM windowed
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
