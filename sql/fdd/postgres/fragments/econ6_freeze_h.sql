-- ECON-6 freezing-weather inputs (econ6_freeze_h).
h AS (
  SELECT operating_status, h.equipment_id, h.timestamp_utc,
    COALESCE(h.weather_service_air_temperature,
      CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val END) AS weather_service_air_temperature,
    h.outdoor_air_intake_damper_position_command AS oa_d,
    h.supply_fan_command, h.supply_fan_operating_status,
    CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
)
