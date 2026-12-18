-- FC3: mixed air above envelope
WITH {{> textbook_fc3_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN mixed_air_temperature IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL AND return_air_temperature IS NOT NULL
       AND (mixed_air_temperature - {{EPS_MAT}}) > (
         CASE WHEN (return_air_temperature + {{EPS_RAT}}) > (outdoor_air_intake_temperature + {{EPS_OAT}})
         THEN return_air_temperature + {{EPS_RAT}} ELSE outdoor_air_intake_temperature + {{EPS_OAT}} END)
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
