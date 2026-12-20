-- FC4 mode hold, hourly OS entry chain inputs.
{{> run_proof_rp_fan}},
{{> mode_hold_asof}},
h AS (
  SELECT history.equipment_id, history.timestamp_utc, history.operating_status,
    outdoor_air_intake_damper_position_command AS oa_d, cooling_valve_position_command AS clg,
    heating_valve_position_command AS htg, mode_asof.mode_known, mode_asof.mode_on,
    {{> fan_on_else_null}} AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
{{> fc4_os_hourly_chain}}
