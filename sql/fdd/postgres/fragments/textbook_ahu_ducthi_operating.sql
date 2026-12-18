-- Operating chain ({> textbook_ahu_ducthi_operating}).
h AS (
  SELECT equipment_id, timestamp_utc,
    discharge_air_static_pressure, discharge_air_static_pressure_setpoint,
    supply_fan_command AS fan, CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history
)
