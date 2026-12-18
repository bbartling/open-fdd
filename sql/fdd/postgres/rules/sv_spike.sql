-- SV-SPIKE: single-sample jump outside the role spike band when run-proof and coverage allow.
WITH {{> sv_sweep_through_valid}},
limits AS (
  SELECT valid.*, ({{SV_SPIKE_LIMIT}}) AS spike_limit
  FROM valid
),
signals AS (
  SELECT limits.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE WHEN ({{REQUIRE_RUN_PROOF}} < 0.5 OR (energized = 1 AND coverage_pct >= {{MINIMUM_ACTIVE_COVERAGE_PCT}}))
      AND previous_value IS NOT NULL
      AND epoch_seconds - previous_epoch <= {{MAX_SILENCE_SECONDS}}
      AND ABS(value - previous_value) > spike_limit * {{SPIKE_SCALE}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM limits
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
