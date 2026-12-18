-- OA-1: Low outdoor-air fraction
WITH {{> textbook_oa1_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR startup_ok = 0 OR oa_mode_ok = 0 THEN 0
      WHEN mixed_air_temperature IS NULL OR return_air_temperature IS NULL OR outdoor_air_intake_temperature IS NULL THEN 0
      WHEN ABS(return_air_temperature - outdoor_air_intake_temperature) <= {{OAT_RAT_GUARD}} THEN 0
      WHEN oa_frac_pct < oa_thr AND fan_on = 1 THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    {{> textbook_proof_active_fan}}
  FROM row_ready
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
