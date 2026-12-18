-- History row for ECON-7 (wx, mech proof columns, fan on; no nested includes).
h AS (
  SELECT
    operating_status,
    h.equipment_id,
    h.timestamp_utc,
    CASE
      WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_temperature
      WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_oa.ref_val
    END AS weather_service_air_temperature,
    CASE
      WHEN h.weather_service_air_temperature IS NOT NULL THEN h.weather_service_air_dew_point_temperature
      WHEN EXTRACT(EPOCH FROM (h.timestamp_utc - wx_oa.ref_ts)) <= {{WEB_ASOF_BOUND_SECONDS}} THEN wx_dp.ref_val
    END AS weather_service_air_dew_point_temperature,
    h.outdoor_air_intake_damper_position_command AS oa_d,
    h.cooling_valve_position_command AS clg,
    {{> mech_proof_role_columns}},
    h.supply_fan_command,
    h.supply_fan_operating_status,
    CASE
      WHEN h.supply_fan_operating_status IS NOT NULL THEN CASE WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN h.supply_fan_command IS NOT NULL THEN CASE WHEN h.supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
  LEFT JOIN wx_web_oa_dp_points wx_dp ON wx_dp.ref_ts = wx_oa.ref_ts
)
