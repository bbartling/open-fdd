-- DMP-1 OA damper and mixed-air inputs ({{> dmp1_h}}).
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    outdoor_air_intake_temperature, mixed_air_temperature,
    outdoor_air_intake_damper_position_command AS oa_d,
    supply_fan_command, supply_fan_operating_status, {{> fan_on_else_null}} AS fan_on
  FROM history
)
