-- FC6: estimated OA fraction mismatch
WITH {{> textbook_fc6_operating}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN mixed_air_temperature IS NULL OR return_air_temperature IS NULL OR outdoor_air_intake_temperature IS NULL OR fan IS NULL THEN 0
      WHEN terminal_unit_discharge_air_total_volume_flow_rate IS NULL OR terminal_unit_discharge_air_total_volume_flow_rate <= 0.0 THEN 0
      WHEN ABS(return_air_temperature - outdoor_air_intake_temperature) < {{OAT_RAT_DELTA_MIN}} THEN 0
      WHEN ABS((mixed_air_temperature - return_air_temperature) / NULLIF(outdoor_air_intake_temperature - return_air_temperature, 0)
               - {{MIN_FLOW_DESIGN}} / NULLIF(terminal_unit_discharge_air_total_volume_flow_rate, 0)) * 100.0 > {{EPS_AIRFLOW}} THEN 1
      ELSE 0 END AS INT) AS raw_fault,
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM staged
),
{{> textbook_confirm_tail}},
{{> output_gated_cov}}
