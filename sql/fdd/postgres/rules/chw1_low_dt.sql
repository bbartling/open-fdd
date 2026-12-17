-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- chw1_low_dt.sql — Low chilled-water ΔT (plant proof required; missing → skip)
WITH {{> run_proof_rp_status}},
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    supply_chilled_water_temperature, return_chilled_water_temperature,
    chilled_water_pump_command AS pump, chiller_operating_status,
    chiller_electric_current, chiller_electric_power,
    chilled_water_volume_flow_rate, pump_operating_status
  FROM history
),
proof AS (SELECT *, {{> plant_proof_on_chw_full}} AS proof_on FROM h),
{{> startup_holdoff_proof_on_proof}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN supply_chilled_water_temperature IS NULL OR return_chilled_water_temperature IS NULL THEN 0
      WHEN proof_on IS NULL OR proof_on = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN (return_chilled_water_temperature - supply_chilled_water_temperature) < {{MIN_DT}} THEN 1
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
