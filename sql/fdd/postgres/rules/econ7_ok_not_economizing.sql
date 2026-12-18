-- ECON-7: Not economizing under favorable weather
WITH {{> textbook_econ7_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 OR startup_ok = 0 THEN 0
      WHEN weather_service_air_temperature IS NULL OR weather_service_air_dew_point_temperature IS NULL OR oa_d IS NULL THEN 0
      WHEN weather_service_air_temperature >= {{ECON7_DB_MIN}} AND weather_service_air_temperature < {{ECON7_DB_MAX}}
       AND weather_service_air_dew_point_temperature < {{ECON7_DP_MAX}} AND cooling_demand = 1 AND oa_d < {{ECON7_DAMPER_MIN}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
