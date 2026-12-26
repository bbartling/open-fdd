-- CHW-3: Plant supply temp outside deadband
WITH {{> textbook_chw3_operating}},
base AS (
  SELECT
    equipment_id, timestamp_utc,
    CAST(CASE
      WHEN supply_chilled_water_temperature_setpoint IS NULL THEN NULL
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN proof_on IS NULL OR proof_on = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN COALESCE(pump, 0) <= 0.01 THEN 0
      WHEN supply_chilled_water_temperature IS NULL THEN 0
      WHEN ABS(supply_chilled_water_temperature - supply_chilled_water_temperature_setpoint) > {{SP_BAND}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> textbook_confirm_tail}}
{{> output_gated}}
