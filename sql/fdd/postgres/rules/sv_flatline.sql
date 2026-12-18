-- SV-FLATLINE: (elapsed max - min) <= flat_tol while energized; setpoint+actuator move exempts flat at sp.
WITH {{> sv_sweep_flatline_through_valid}}, {{> textbook_sv_flatline_window}},
elapsed_window AS (
  SELECT segments_window.*,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}} AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
      AND window_first_prev_epoch >= segment_start_epoch AND window_first_prev_value < window_min
      THEN window_first_prev_value ELSE window_min END AS elapsed_window_min,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}} AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
      AND window_first_prev_epoch >= segment_start_epoch AND window_first_prev_value > window_max
      THEN window_first_prev_value ELSE window_max END AS elapsed_window_max FROM segments_window
),
signals AS (
  SELECT elapsed_window.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0 ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE WHEN segment_start_epoch <= epoch_seconds - {{FLATLINE_SECONDS}} AND elapsed_window_max - elapsed_window_min <= {{SV_FLATLINE_TOL}}
      AND energized = 1 AND NOT (window_sp_missing = 0 AND window_track_err IS NOT NULL AND window_track_err <= {{TRACK_TOL}} AND actuator_moved = 1)
      THEN 1 ELSE 0 END AS INT) AS raw_fault FROM elapsed_window
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
