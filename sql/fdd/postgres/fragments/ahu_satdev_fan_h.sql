-- AHU-SATDEV fan-gated SAT inputs ({{> ahu_satdev_fan_h}}).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    discharge_air_temperature, discharge_air_temperature_setpoint,
    supply_fan_command, supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on
  FROM history
)
