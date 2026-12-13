-- Fan-restart holdoff (mode_stable): fan must stay on for MODE_DELAY_ROWS samples, this one included.
-- Used inside a subquery that already exposes fan_on, equipment_id and timestamp_utc.
CASE
  WHEN COALESCE(fan_on, 0) = 0 THEN 0
  WHEN SUM(CASE WHEN COALESCE(fan_on, 0) = 0 THEN 1 ELSE 0 END) OVER (
    PARTITION BY equipment_id ORDER BY timestamp_utc
    ROWS BETWEEN {{MODE_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW
  ) = 0 THEN 1
  ELSE 0
END
