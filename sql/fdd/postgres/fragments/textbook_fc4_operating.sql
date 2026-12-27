-- FC4 mode state, hourly OS entry chain inputs.
{{> run_proof_rp_fan}},
h AS (
  SELECT history.equipment_id, history.timestamp_utc, history.operating_status,
    outdoor_air_intake_damper_position_command AS oa_d, cooling_valve_position_command AS clg,
    heating_valve_position_command AS htg,
    {{> mode_state}},
    {{> fan_on_else_null}} AS fan_on
  FROM history
),
{{> fc4_os_hourly_chain}}
