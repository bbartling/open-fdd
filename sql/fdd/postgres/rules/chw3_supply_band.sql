-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- chw3_supply_band.sql — Plant supply temp outside deadband
WITH {{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_chilled_water_temperature, supply_chilled_water_temperature_setpoint,
    chilled_water_pump_command AS pump,
    pump_operating_status, chiller_operating_status, chilled_water_volume_flow_rate
  FROM history
),
proof AS (
  SELECT *, {{> plant_proof_on_chw}} AS proof_on FROM h
),
{{> startup_holdoff_proof_on_proof}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN proof_on IS NULL OR proof_on = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN COALESCE(pump, 0) <= 0.01 THEN 0
      WHEN supply_chilled_water_temperature IS NULL OR supply_chilled_water_temperature_setpoint IS NULL THEN 0
      WHEN ABS(supply_chilled_water_temperature - supply_chilled_water_temperature_setpoint) > {{SP_BAND}} THEN 1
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
