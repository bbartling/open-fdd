-- TRIM-1: Duct static trim advisory
WITH {{> textbook_trim1_operating}},
base AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN supply_fan_operating_status IS NOT NULL AND supply_fan_operating_status <= {{FAN_ON_MIN}} THEN 0
      WHEN supply_fan_operating_status IS NULL AND supply_fan_command IS NOT NULL AND supply_fan_command <= {{FAN_ON_MIN}} THEN 0
      WHEN discharge_air_static_pressure IS NULL OR discharge_air_static_pressure_reset_request_count IS NULL THEN 0
      WHEN discharge_air_static_pressure > {{DUCT_HI}}
       AND discharge_air_static_pressure_reset_request_count <= {{REQUEST_LO}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active,
{{> textbook_trim1_fan_tail}}
  FROM history
),
{{> textbook_gated_output}}
