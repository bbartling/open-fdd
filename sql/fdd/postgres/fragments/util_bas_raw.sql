-- Utility BAS energy rows with forward delta ({{> util_bas_raw}}).
bas_raw AS (
  SELECT
    timestamp_utc,
    electric_energy,
    electric_power,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (ORDER BY timestamp_utc) - timestamp_utc
    )) AS dt_seconds
  FROM history
  WHERE electric_energy IS NOT NULL OR electric_power IS NOT NULL
)
