-- Trailing window aggregates and elapsed-window bounds for SV-FLATLINE ({{> textbook_sv_flatline_window}}).
-- "Flat" is a rate: less than the tolerance in FLATLINE_SECONDS. A sensor that only shows larger steps (half degrees, whole
-- percent) needs as many times longer to show that rate, at most 12 times. Its step is the smallest change between values it holds:
-- shown twice in a row, or for 20 minutes. One odd or averaged reading is not held. A sensor with fewer than 2.5 such changes
-- a day (or fewer than 3) stands still: its jumps say nothing about its display, and it keeps the plain window. When it changed twice or
-- more and never stood longer than 9.6 hours (24 / 2.5) or than its step explains, nobody can tell: a third change may lie just outside
-- the window. It is not judged (unclear = 1).
next_reading AS (
  SELECT equipment_id, series_id, epoch_seconds, value, LEAD(value) OVER w AS next_value, LEAD(epoch_seconds) OVER w AS next_value_epoch
  FROM valid WINDOW w AS (PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds)
),
held_change AS (
  SELECT equipment_id, series_id, epoch_seconds,
    ABS(value - LAG(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds)) AS change
  FROM next_reading WHERE ABS(next_value - value) <= 0.000001 OR next_value_epoch - epoch_seconds >= 1200
),
stand AS (
  SELECT equipment_id, series_id, epoch_seconds, change,
    epoch_seconds - LAG(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds) AS stood_seconds
  FROM held_change WHERE change > 0.000001
),
sensor_step AS (
  SELECT equipment_id, series_id, MIN(change) AS value_step, COUNT(*) AS step_count,
    MIN(epoch_seconds) AS first_change_epoch, MAX(epoch_seconds) AS last_change_epoch, MAX(stood_seconds) AS longest_stood_seconds
  FROM stand GROUP BY equipment_id, series_id
),
windowed AS (
  SELECT valid.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_epoch,
    MIN(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_min,
    MAX(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_max,
    FIRST_VALUE(previous_value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_value,
    FIRST_VALUE(previous_epoch) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_epoch,
    COUNT(*) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_samples,
    MAX(CASE WHEN ABS(value - previous_value) > {{SV_FLATLINE_TOL}} THEN epoch_seconds END)
      OVER (PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING) AS moved_epoch,
    -- a slow sensor has one or two readings per window: two or three equal ones are chance, four are a flat line
    LAG(value, 2) OVER (PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds) AS third_value,
    LAG(value, 3) OVER (PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds) AS fourth_value,
    MAX(CASE WHEN control_sp IS NULL THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_sp_missing,
    MAX(CASE WHEN control_sp IS NULL THEN NULL ELSE ABS(value - control_sp) END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_track_err
  FROM valid
),
segments_window AS (
  SELECT windowed.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_start_epoch,
    MAX(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_end_epoch,  -- shorter than the window: not judged
    COUNT(*) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_readings,  -- fewer than four: not judged either
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id) AS series_start_epoch,
    MAX(epoch_seconds) OVER (PARTITION BY equipment_id, series_id) AS series_end_epoch
  FROM windowed
),
elapsed_window AS (
  SELECT segments_window.*, value_step,
    CASE WHEN window_samples >= 3 OR (ABS(value - third_value) <= {{SV_FLATLINE_TOL}} AND ABS(value - fourth_value) <= {{SV_FLATLINE_TOL}}) THEN 1 ELSE 0 END AS enough_alike,
    epoch_seconds - COALESCE(moved_epoch, segment_start_epoch) AS flat_seconds,
    CASE WHEN value_step IS NULL OR value_step <= {{SV_FLATLINE_TOL}} THEN 1.0
      WHEN step_count < 3 OR step_count * 86400.0 < 2.5 * (series_end_epoch - series_start_epoch) THEN 1.0
      WHEN value_step > 12.0 * {{SV_FLATLINE_TOL}} THEN 12.0
      ELSE value_step / {{SV_FLATLINE_TOL}} END * {{FLATLINE_SECONDS}} AS flat_seconds_needed,
    CASE WHEN value_step > {{SV_FLATLINE_TOL}} AND step_count >= 2
      AND (step_count < 3 OR step_count * 86400.0 < 2.5 * (series_end_epoch - series_start_epoch))
      AND longest_stood_seconds <= 34560 AND longest_stood_seconds * {{SV_FLATLINE_TOL}} <= value_step * {{FLATLINE_SECONDS}}
      AND first_change_epoch - series_start_epoch <= 34560
      AND (first_change_epoch - series_start_epoch) * {{SV_FLATLINE_TOL}} <= value_step * {{FLATLINE_SECONDS}}
      AND series_end_epoch - last_change_epoch <= 34560
      AND (series_end_epoch - last_change_epoch) * {{SV_FLATLINE_TOL}} <= value_step * {{FLATLINE_SECONDS}} THEN 1 ELSE 0 END AS unclear,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}} AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
      AND window_first_prev_epoch >= segment_start_epoch AND window_first_prev_value < window_min
      THEN window_first_prev_value ELSE window_min END AS elapsed_window_min,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}} AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
      AND window_first_prev_epoch >= segment_start_epoch AND window_first_prev_value > window_max
      THEN window_first_prev_value ELSE window_max END AS elapsed_window_max
  FROM segments_window
  LEFT JOIN sensor_step USING (equipment_id, series_id)
)
