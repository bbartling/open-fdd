-- Utility BAS energy rows with forward delta ({{> util_bas_raw}}).
-- Mirrors open_fdd.parity.metric_twins._bas_kwh_series: energy-first validation;
-- present nonfinite electric_energy drops the row (no power fallback); finite energy
-- is kept even when electric_power is nonfinite.
bas_raw AS (
  SELECT
    timestamp_utc,
    electric_energy,
    electric_power,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (ORDER BY timestamp_utc) - timestamp_utc
    )) AS dt_seconds
  FROM history
  WHERE (
    electric_energy IS NOT NULL OR electric_power IS NOT NULL
  )
  AND NOT (
    electric_energy IS NOT NULL
    AND NOT (
      CAST(electric_energy AS DOUBLE PRECISION) > '-Infinity'
      AND CAST(electric_energy AS DOUBLE PRECISION) < 'Infinity'
    )
  )
  AND (
    electric_energy IS NOT NULL
    OR electric_power IS NULL
    OR (
      CAST(electric_power AS DOUBLE PRECISION) > '-Infinity'
      AND CAST(electric_power AS DOUBLE PRECISION) < 'Infinity'
    )
  )
)
