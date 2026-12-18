-- VLV-1 run-proof inputs ({{> textbook_vlv1_operating}}).
{{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature AS sat,
    discharge_air_temperature_setpoint AS sat_sp,
    mixed_air_temperature AS mat,
    cooling_valve_position_command AS clg,
    supply_fan_command,
    supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on
  FROM history
)
