-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- chw4_flow_high.sql — Flow high at max pump
WITH {{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    chilled_water_volume_flow_rate,
    chilled_water_pump_command AS pump,
    pump_operating_status, chiller_operating_status
  FROM history
),
proof AS (
  SELECT *, {{> plant_proof_on_chw_pump}} AS proof_on FROM h
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN proof_on IS NULL OR proof_on = 0 THEN 0
      WHEN chilled_water_volume_flow_rate IS NULL OR pump IS NULL THEN 0
      WHEN pump >= {{PUMP_HI}} AND chilled_water_volume_flow_rate > {{FLOW_HI}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    {{> run_proof_proof_active}}
  FROM proof
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
