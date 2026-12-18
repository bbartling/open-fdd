-- VLV-1: cooling valve leakage with valve commanded closed (SAT_ERR, MAT_LEAK_DELTA SI).
WITH {{> textbook_vlv1_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN clg IS NULL OR discharge_air_temperature IS NULL THEN 0
      WHEN clg <= 5.0 AND (
        (discharge_air_temperature_setpoint IS NOT NULL AND discharge_air_temperature < discharge_air_temperature_setpoint - {{SAT_ERR}})
        OR (mixed_air_temperature IS NOT NULL AND discharge_air_temperature < mixed_air_temperature - {{MAT_LEAK_DELTA}})
      ) THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> textbook_confirm_tail}}
{{> output_gated}}
