-- AHU-DUCTHI static pressure inputs ({{> ahu_ducthi_h}}).
h AS (
  SELECT equipment_id, timestamp_utc,
    discharge_air_static_pressure, discharge_air_static_pressure_setpoint,
    supply_fan_command AS fan, {{> fan_on_else_null}} AS fan_on
  FROM history
)
