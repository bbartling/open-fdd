-- Per-sample delta and dt_hours for SV-RATE ({{> textbook_sv_rate_intervals}}).
rates AS (
  SELECT valid.*, (epoch_seconds - previous_epoch) / 3600.0 AS dt_hours, ABS(value - previous_value) AS delta
  FROM valid
)
