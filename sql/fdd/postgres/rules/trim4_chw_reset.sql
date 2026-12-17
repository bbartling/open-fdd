-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- trim4_chw_reset.sql — CHW plant reset advisory
WITH {{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_chilled_water_temperature,
    chilled_water_reset_request_count,
    pump_operating_status,
    chiller_operating_status,
    chilled_water_volume_flow_rate,
    chilled_water_pump_command,
    {{> plant_proof_on_run_status}} AS proof_on
  FROM history
),
{{> startup_holdoff_proof_or_operating_null_gt005}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN proof_on = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN supply_chilled_water_temperature IS NULL THEN 0
      WHEN supply_chilled_water_temperature < {{CHW_LO}}
       AND chilled_water_reset_request_count <= {{REQUEST_LO}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    {{> run_proof_proof_active}}
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
