-- ECON-5 preheat inputs ({{> econ5_preheat_h}}).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    preheat_heating_coil_outlet_air_temperature, discharge_air_temperature_setpoint, outdoor_air_intake_temperature,
    COALESCE(heating_valve_position_command, 0.0) AS htg, supply_fan_command, supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on
  FROM history
)
