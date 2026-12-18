-- Textbook plumbing (textbook_vav3_operating).
{{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    outdoor_air_intake_temperature, discharge_air_volume_flow_rate,
    terminal_unit_heating_valve_position_command AS rh,
    supply_fan_command,
    supply_fan_operating_status,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on

  FROM history
)
