-- ECON-4 mixed-air inputs and OA fraction thresholds (econ4_oa_h).
h AS (
  SELECT h.operating_status, h.equipment_id, h.timestamp_utc,
    h.mixed_air_temperature, h.return_air_temperature,
    CASE
  WHEN COUNT(h.outdoor_air_intake_temperature) OVER (PARTITION BY h.equipment_id) > 0 THEN h.outdoor_air_intake_temperature
  ELSE COALESCE(h.weather_service_air_temperature,
    CASE WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val END)
END AS outdoor_air_intake_temperature,
    h.outdoor_air_intake_damper_position_command,
    h.supply_fan_command, h.supply_fan_operating_status,
    CASE
  WHEN h.outdoor_air_intake_minimum IS NULL OR h.outdoor_air_intake_minimum < 0 OR h.outdoor_air_intake_minimum > 100 THEN {{OA_MIN_PCT}}
  WHEN h.outdoor_air_intake_minimum = 0 THEN NULL
  WHEN h.outdoor_air_intake_minimum - {{OA_MIN_MARGIN_PCT}} > 0 THEN h.outdoor_air_intake_minimum - {{OA_MIN_MARGIN_PCT}}
  ELSE 0.0
END AS oa_thr,
CASE
  WHEN h.outdoor_air_intake_minimum IS NOT NULL AND h.outdoor_air_intake_minimum > 0 AND h.outdoor_air_intake_minimum <= 100 THEN 1
  WHEN h.outdoor_air_intake_damper_position_command IS NOT NULL
   AND h.outdoor_air_intake_damper_position_command < {{MIN_OA_DAMPER_PCT}} THEN 0
  ELSE 1
END AS oa_mode_ok,
    CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
)
