-- Dew-point samples on the site weather timeline, keyed by ``ref_ts``. Join to ``wx_oa_asof`` on ``ref_ts``
-- so economizer rules read dew point from the same weather row as the dry-bulb as-of (#1952).
wx_web_oa_dp_points AS (
  SELECT timestamp_utc AS ref_ts, MAX(weather_service_air_dew_point_temperature) AS ref_val
  FROM weather
  WHERE weather_service_air_dew_point_temperature IS NOT NULL
  GROUP BY timestamp_utc
)
