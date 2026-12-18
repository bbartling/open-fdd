-- ECON-4: Low estimated outdoor-air fraction
WITH {{> textbook_econ4_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR startup_ok = 0 OR oa_mode_ok = 0 THEN 0
      WHEN fan_on = 1 AND mixed_air_temperature IS NOT NULL AND return_air_temperature IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL
       AND ABS(return_air_temperature - outdoor_air_intake_temperature) > {{OAT_RAT_DELTA_MIN}}
       AND ((mixed_air_temperature - return_air_temperature) / NULLIF(outdoor_air_intake_temperature - return_air_temperature, 0)) * 100.0 < oa_thr
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
