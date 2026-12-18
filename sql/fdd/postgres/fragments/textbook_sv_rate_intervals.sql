-- Per-sample delta, dt_hours, and over_rate for SV-RATE ({{> textbook_sv_rate_intervals}}).
rates AS (
  SELECT valid.*, (epoch_seconds - previous_epoch) / 3600.0 AS dt_hours, ABS(value - previous_value) AS delta
  FROM valid
),
flagged AS (
  SELECT rates.*,
    CAST(CASE
      WHEN previous_epoch IS NULL OR epoch_seconds - previous_epoch > {{MAX_GAP_HOURS}} * 3600.0 THEN 0
      WHEN dt_hours IS NULL OR dt_hours <= 0.0 THEN 0
      WHEN delta / dt_hours > {{SV_RATE_THRESHOLD}} THEN 1
      ELSE 0 END AS INT) AS over_rate
  FROM rates
)
