-- CHW-2: DP below SP at max pump speed
WITH {{> textbook_chw2_operating}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN chilled_water_pressure_delta_setpoint IS NULL THEN NULL
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN proof_on IS NULL OR proof_on = 0 THEN 0
      WHEN chilled_water_pressure_delta IS NULL OR pump IS NULL THEN 0
      WHEN pump >= {{PUMP_HI}} AND chilled_water_pressure_delta < chilled_water_pressure_delta_setpoint - {{DP_MARGIN}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM proof
),
{{> textbook_confirm_tail}}
{{> output_gated}}
