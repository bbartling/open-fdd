-- UTIL-MONTHLY BAS and bill monthly sums ({{> util_monthly_rollups}}).
bas_monthly AS (
  SELECT
    to_char(timestamp_utc AT TIME ZONE 'UTC', 'YYYY-MM') AS billing_period,
    SUM(
      COALESCE(
        CAST(electric_energy AS DOUBLE PRECISION),
        CASE
          WHEN dt_seconds > 0.0 AND dt_seconds <= ({{MAX_GAP_HOURS}} * 3600.0)
          THEN CAST(electric_power AS DOUBLE PRECISION) * dt_seconds / 3600.0
          ELSE NULL
        END
      )
    ) AS bas_kwh
  FROM bas_raw
  GROUP BY 1
),
util AS (
  SELECT
    billing_period,
    CAST(electric_energy AS DOUBLE PRECISION) AS util_kwh
  FROM utility_monthly
  WHERE electric_energy IS NOT NULL
    AND CAST(electric_energy AS DOUBLE PRECISION) < 'Infinity'
    AND CAST(electric_energy AS DOUBLE PRECISION) > '-Infinity'
)
