-- Textbook plumbing (textbook_vav4_operating).
{{> run_proof_rp_status}},
{{> mode_hold_asof}},
h AS (
  SELECT
    operating_status,
    history.equipment_id,
    history.timestamp_utc,
    discharge_air_volume_flow_rate,
    damper_position AS dmp,
    supply_fan_command,
    supply_fan_operating_status,
    mode_asof.mode_known,
    mode_asof.mode_on,
    {{> fan_on_vav_airflow}} AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
)
