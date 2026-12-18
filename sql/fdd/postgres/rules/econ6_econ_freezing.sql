-- ECON-6: Economizer open in freezing web weather
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> textbook_econ6_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN startup_ok = 0 OR COALESCE(fan_on, 0) = 0 THEN 0
      WHEN weather_service_air_temperature IS NULL OR oa_d IS NULL THEN 0
      WHEN weather_service_air_temperature < {{ECON6_OAT_MAX}} AND oa_d > {{ECON6_DAMPER_MAX}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
