-- Effective outdoor air for a rule whose FROM is `history h LEFT JOIN wx_oa_asof wx_oa`.
-- A bound BAS series (any non-NULL sample) is the role, including its per-sample NULLs.
-- With no BAS sample, the value is the weather series: the history weather column, else the
-- weather table as-of within WEB_ASOF_BOUND_SECONDS. Same as pandas oa_t_effective injection.
CASE
  WHEN COUNT(h.outdoor_air_intake_temperature) OVER (PARTITION BY h.equipment_id) > 0 THEN h.outdoor_air_intake_temperature
  ELSE COALESCE(h.weather_service_air_temperature,
    CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val END)
END
