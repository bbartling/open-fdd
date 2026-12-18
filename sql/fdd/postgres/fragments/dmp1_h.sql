-- DMP-1 OA damper and mixed-air inputs (dmp1_h).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    outdoor_air_intake_temperature, mixed_air_temperature,
    outdoor_air_intake_damper_position_command AS oa_d,
    supply_fan_command, supply_fan_operating_status, CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history
)
