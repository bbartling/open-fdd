-- ECON-2: Economizing in unfavorable outdoor air
WITH {{> run_proof_rp_status}},
base AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN outdoor_air_intake_temperature IS NOT NULL AND outdoor_air_intake_damper_position_command IS NOT NULL
       AND CAST(outdoor_air_intake_temperature AS DOUBLE PRECISION) > {{ECON2_OAT_HI}}
       AND CAST(outdoor_air_intake_damper_position_command AS DOUBLE PRECISION) > {{ECON2_DAMPER}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM history
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
