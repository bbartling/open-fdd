-- XS-MIX: mixed air outside outdoor/return envelope (MIX_BAND) while proven on.
WITH {{> textbook_xs_mix_operating}},
base AS (
  SELECT equipment_id, timestamp_utc, assessment,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN fan_on = 0 OR mixed_air_temperature IS NULL OR env_lo IS NULL THEN 0
      WHEN mixed_air_temperature < env_lo - {{MIX_BAND}} THEN 1
      WHEN mixed_air_temperature > env_hi + {{MIX_BAND}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM scoped
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> xs_mix_streak_final}}
{{> xs_mix_runproof_output}}
