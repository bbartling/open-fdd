-- Effective web dew point for economizer rules. FROM ``history h`` with ``wx_oa_asof wx_oa`` and
-- ``wx_web_oa_dp_points wx_dp ON wx_dp.ref_ts = wx_oa.ref_ts``. Same source row as dry-bulb (#1952): the equipment
-- history columns when the equipment has its own dry-bulb sample, else dew point at the site as-of timestamp.
CASE
  WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_dew_point_temperature
  WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_dp.ref_val
END
