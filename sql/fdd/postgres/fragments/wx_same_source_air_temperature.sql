-- Effective web dry-bulb for economizer rules. FROM ``history h`` with ``wx_oa_asof`` aliased ``wx_oa``.
-- When the equipment carries its own sample, use that row only; else the site weather as-of within the bound (#1952).
CASE
  WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_temperature
  WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val
END
