-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- econ7_ok_not_economizing.sql — Economizer OK but not economizing
WITH {{> run_proof_rp_fan}},
{{> wx_oa_asof}},
{{> wx_econ_dew_points}},
{{> econ7_h}},
{{> mech_proof_pick}},
{{> econ7_cooling_demand}},
{{> fan_startup_holdoff_demand}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN weather_service_air_temperature IS NULL OR weather_service_air_dew_point_temperature IS NULL OR oa_d IS NULL THEN 0
      WHEN weather_service_air_temperature >= {{ECON7_DB_MIN}} AND weather_service_air_temperature < {{ECON7_DB_MAX}}
       AND weather_service_air_dew_point_temperature < {{ECON7_DP_MAX}}
       AND cooling_demand = 1 AND oa_d < {{ECON7_DAMPER_MIN}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    {{> econ7_proof_active}}
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
