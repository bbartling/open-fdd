-- AHU-SIMUL valve inputs ({{> ahu_simul_h}}).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    heating_valve_position_command AS htg, cooling_valve_position_command AS clg,
    supply_fan_command, supply_fan_operating_status, {{> fan_on_else_null}} AS fan_on
  FROM history
)
