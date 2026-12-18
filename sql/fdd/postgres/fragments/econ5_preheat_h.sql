-- ECON-5 preheat inputs (econ5_preheat_h).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    preheat_heating_coil_outlet_air_temperature, discharge_air_temperature_setpoint, outdoor_air_intake_temperature,
    COALESCE(heating_valve_position_command, 0.0) AS htg, supply_fan_command, supply_fan_operating_status,
    CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history
)
