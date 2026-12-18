-- AHU-SIMUL valve inputs (ahu_simul_h).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    heating_valve_position_command AS htg, cooling_valve_position_command AS clg,
    supply_fan_command, supply_fan_operating_status, CASE
  WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
  ELSE NULL
END AS fan_on
  FROM history
)
