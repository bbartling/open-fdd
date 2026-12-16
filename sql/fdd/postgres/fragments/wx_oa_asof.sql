-- Site weather outdoor-air temperature, as-of each history timestamp (latest sample at or before
-- the row). Rules that need effective OA join this as wx_oa and apply WEB_ASOF_BOUND_SECONDS.
wx_oa_points AS (
  SELECT timestamp_utc AS ref_ts, MAX(weather_service_air_temperature) AS ref_val
  FROM weather
  WHERE weather_service_air_temperature IS NOT NULL
  GROUP BY timestamp_utc
),
wx_oa_pos AS (
  SELECT timestamp_utc, asof_kind,
    MAX(CASE WHEN asof_kind = 0 THEN timestamp_utc END)
      OVER (ORDER BY timestamp_utc, asof_kind ROWS UNBOUNDED PRECEDING) AS ref_ts
  FROM (
    SELECT ref_ts AS timestamp_utc, 0 AS asof_kind FROM wx_oa_points
    UNION ALL
    SELECT DISTINCT timestamp_utc, 1 AS asof_kind FROM history
  ) wx_oa_times
),
wx_oa_asof AS (
  SELECT p.timestamp_utc, w.ref_ts, w.ref_val
  FROM wx_oa_pos p
  JOIN wx_oa_points w ON w.ref_ts = p.ref_ts
  WHERE p.asof_kind = 1
)
