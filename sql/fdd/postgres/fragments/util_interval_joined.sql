-- UTIL-INTERVAL BAS and utility interval alignment ({{> util_interval_joined}}).
bas AS (
  SELECT
    timestamp_utc,
    COALESCE(
      CAST(electric_energy AS DOUBLE PRECISION),
      CASE
        WHEN dt_seconds > 0.0 AND dt_seconds <= ({{MAX_GAP_HOURS}} * 3600.0)
        THEN CAST(electric_power AS DOUBLE PRECISION) * dt_seconds / 3600.0
        ELSE NULL
      END
    ) AS bas_kwh
  FROM bas_raw
),
util AS (
  SELECT
    timestamp_utc,
    CAST(electric_energy AS DOUBLE PRECISION) AS util_kwh
  FROM utility_interval
  WHERE electric_energy IS NOT NULL
    AND CAST(electric_energy AS DOUBLE PRECISION) < 'Infinity'
    AND CAST(electric_energy AS DOUBLE PRECISION) > '-Infinity'
),
joined AS (
  SELECT
    b.timestamp_utc,
    b.bas_kwh,
    u.util_kwh
  FROM bas b
  INNER JOIN util u ON b.timestamp_utc = u.timestamp_utc
  WHERE b.bas_kwh IS NOT NULL
)
