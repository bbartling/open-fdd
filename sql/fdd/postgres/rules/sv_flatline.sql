-- SV-FLATLINE: (elapsed max - min) <= flat_tol while energized; setpoint+actuator move exempts flat at sp.
WITH {{> sv_sweep_flatline_through_valid}}, {{> textbook_sv_flatline_window}},
signals AS (
  SELECT elapsed_window.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds OR segment_end_epoch - segment_start_epoch < {{FLATLINE_SECONDS}} THEN 0.0 ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE WHEN segment_start_epoch <= epoch_seconds - {{FLATLINE_SECONDS}} AND elapsed_window_max - elapsed_window_min <= {{SV_FLATLINE_TOL}}
      AND (window_samples >= 3 OR (ABS(value - third_value) <= {{SV_FLATLINE_TOL}} AND ABS(value - fourth_value) <= {{SV_FLATLINE_TOL}}))
      AND flat_seconds >= flat_seconds_needed - 1 AND energized = 1 AND NOT (window_sp_missing = 0 AND window_track_err IS NOT NULL AND window_track_err <= {{TRACK_TOL}} AND actuator_moved = 1)
      THEN 1 ELSE 0 END AS INT) AS raw_fault FROM elapsed_window
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
