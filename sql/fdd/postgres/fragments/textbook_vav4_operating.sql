-- Textbook plumbing (textbook_vav4_operating).
{{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    history.equipment_id,
    history.timestamp_utc,
    discharge_air_volume_flow_rate,
    damper_position AS dmp,
    supply_fan_command,
    supply_fan_operating_status,
    {{> mode_state}},
    {{> fan_on_vav_airflow}} AS fan_on
  FROM history
)
