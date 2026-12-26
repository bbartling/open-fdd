-- Trailing window aggregates and elapsed-window bounds for SV-FLATLINE ({{> textbook_sv_flatline_window}}).
windowed AS (
  SELECT valid.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_epoch,
    MIN(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_min,
    MAX(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_max,
    FIRST_VALUE(previous_value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_value,
    FIRST_VALUE(previous_epoch) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_first_prev_epoch,
    COUNT(*) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_samples,
    LAG(value, 2) OVER (PARTITION BY equipment_id, series_id, data_segment ORDER BY epoch_seconds) AS third_value,  -- two equal readings are chance; three are a flat line
    MAX(CASE WHEN control_sp IS NULL THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_sp_missing,
    MAX(CASE WHEN control_sp IS NULL THEN NULL ELSE ABS(value - control_sp) END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds RANGE BETWEEN {{FLATLINE_SECONDS}} PRECEDING AND CURRENT ROW) AS window_track_err
  FROM valid
),
segments_window AS (
  SELECT windowed.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_start_epoch,
    MAX(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_end_epoch  -- shorter than the window: not judged
  FROM windowed
),
elapsed_window AS (
  SELECT segments_window.*,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}} AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
      AND window_first_prev_epoch >= segment_start_epoch AND window_first_prev_value < window_min
      THEN window_first_prev_value ELSE window_min END AS elapsed_window_min,
    CASE WHEN window_first_epoch > epoch_seconds - {{FLATLINE_SECONDS}} AND window_first_prev_epoch <= epoch_seconds - {{FLATLINE_SECONDS}}
      AND window_first_prev_epoch >= segment_start_epoch AND window_first_prev_value > window_max
      THEN window_first_prev_value ELSE window_max END AS elapsed_window_max
  FROM segments_window
)
