-- Web dry bulb on history h with wx_oa_asof wx_oa (MECH-OAT; never BAS intake temp).
COALESCE(h.weather_service_air_temperature,
  CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val END) AS weather_service_air_temperature,
