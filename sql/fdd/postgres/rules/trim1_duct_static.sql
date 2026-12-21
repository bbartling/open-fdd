-- TRIM-1: Duct static trim advisory
WITH {{> textbook_trim1_operating}},
fan AS (SELECT *, {{> fan_on_else_null}} AS fan_on FROM history),
base AS (
  SELECT operating_status, equipment_id, timestamp_utc, fan_on,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN fan_on = 0 THEN 0
      WHEN discharge_air_static_pressure IS NULL OR discharge_air_static_pressure_reset_request_count IS NULL THEN 0
      WHEN discharge_air_static_pressure > {{DUCT_HI}}
       AND discharge_air_static_pressure_reset_request_count <= {{REQUEST_LO}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN fan_on = 0 THEN 0 WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0 ELSE 1 END AS proof_active
  FROM fan
),
{{> textbook_gated_output}}
