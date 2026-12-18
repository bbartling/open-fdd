-- Trailing window aggregates for SV-FLATLINE ({{> textbook_sv_flatline_window}}).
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
segments_window AS (
  SELECT windowed.*,
    MIN(epoch_seconds) OVER (PARTITION BY equipment_id, series_id, data_segment) AS segment_start_epoch
  FROM windowed
)
