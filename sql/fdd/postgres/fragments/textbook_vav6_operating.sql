-- Textbook plumbing (textbook_vav6_operating).
{{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    outdoor_air_intake_temperature,
    cooling_operating_mode_status,
    terminal_unit_heating_valve_position_command AS rh
  FROM history
)
