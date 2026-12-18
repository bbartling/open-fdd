-- UTIL-INTERVAL BAS and utility interval alignment ({{> util_interval_joined}}).
bas AS (
  SELECT
    timestamp_utc,
    COALESCE(
      CAST(electric_energy AS DOUBLE PRECISION),
      CASE
        WHEN dt_seconds > 0.0 AND dt_seconds <= ({{MAX_GAP_HOURS}} * 3600.0)
        THEN CAST(electric_power AS DOUBLE PRECISION) * dt_seconds / 3600.0
        ELSE 0.0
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
),
joined AS (
  SELECT
    b.timestamp_utc,
    ABS(COALESCE(b.bas_kwh, 0.0) - COALESCE(u.util_kwh, 0.0)) AS abs_err
  FROM bas b
  INNER JOIN util u ON b.timestamp_utc = u.timestamp_utc
)
