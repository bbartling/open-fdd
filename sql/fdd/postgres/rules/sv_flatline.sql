-- SV-FLATLINE: sensor stuck / flatline.
-- A series is a flatline while its elapsed-time trailing window of FLATLINE_HOURS has
-- (max - min) <= the per-role flat_tol (temperature roles follow FLATLINE_TOL; humidity uses its own),
-- the run proof is on, and the window is long enough. Confirm is CONFIRM_SECONDS of held time.
--
-- Control-context exemption (#2000): for mapped roles (discharge / zone / CHW supply air or water
-- temperature), a flat window is NOT a fault when both hold for the whole window:
--   1) the mapped setpoint is bound and |sensor - sp| <= TRACK_TOL on every sample in the window;
--   2) at least one mapped actuator is bound and its own-timeline range over FLATLINE_SECONDS is
--      >= ACTUATOR_MOVE (PERCENT). Actuator movement is measured on wide history (not only at
--      sparse sensor sample times), then carried as-of to each sensor row.
-- Unbound setpoint or actuators never exempt (conservative: tracking alone cannot tell a stuck
-- sensor sitting at setpoint from a healthy loop). Roles outside the map keep the span-only test.
-- flat_tol remains the orthogonal span / resolution band.
WITH {{> sv_sweep_flatline_through_valid}},
windowed AS (
  SELECT valid.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_epoch,
    MIN(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_min,
    MAX(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_max,
    FIRST_VALUE(previous_value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_value,
    FIRST_VALUE(previous_epoch) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_epoch,
    MAX(CASE WHEN control_sp IS NULL THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_sp_missing,
    MAX(CASE WHEN control_sp IS NULL THEN NULL ELSE ABS(value - control_sp) END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_track_err
  FROM valid
),
segments0 AS (
  SELECT windowed.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_start_epoch
  FROM windowed
),
elapsed_window AS (
  SELECT segments0.*,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch >= segment_start_epoch
           AND window_first_prev_value < window_min
         THEN window_first_prev_value ELSE window_min END AS elapsed_window_min,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
           AND window_first_prev_epoch >= segment_start_epoch
           AND window_first_prev_value > window_max
         THEN window_first_prev_value ELSE window_max END AS elapsed_window_max
  FROM segments0
),
signals AS (
  SELECT elapsed_window.*,
    CASE WHEN next_epoch IS NULL OR next_epoch <= epoch_seconds THEN 0.0
         ELSE next_epoch - epoch_seconds END AS dt_seconds,
    CAST(CASE
      WHEN (segment_start_epoch <= epoch_seconds - {{FLATLINE_SECONDS}})
       AND (elapsed_window_max - elapsed_window_min <= {{SV_FLATLINE_TOL}})
       AND energized = 1
       AND NOT (
         window_sp_missing = 0
         AND window_track_err IS NOT NULL
         AND window_track_err <= {{TRACK_TOL}}
         AND actuator_moved = 1
       )
      THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM elapsed_window
),
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
