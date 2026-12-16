-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- chw1_low_dt.sql — Low chilled-water ΔT
-- Operational proof required: status / current / power / flow / pump cmd.
-- Missing proof → 0 fault hours (pandas twin returns SKIPPED_MISSING_ROLES).
-- Proven off (zeros) → 0 fault hours.
WITH {{> run_proof_rp_status}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_chilled_water_temperature, return_chilled_water_temperature,
    chilled_water_pump_command AS pump,
    chiller_operating_status,
    chiller_electric_current,
    chiller_electric_power,
    chilled_water_volume_flow_rate,
    pump_operating_status
  FROM history
),
proof AS (
  SELECT
    *,
    CASE
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_electric_current IS NOT NULL THEN CASE WHEN chiller_electric_current > 0.5 THEN 1 ELSE 0 END
      WHEN chiller_electric_power IS NOT NULL THEN CASE WHEN chiller_electric_power > 0.5 THEN 1 ELSE 0 END
      WHEN chilled_water_volume_flow_rate IS NOT NULL THEN CASE WHEN chilled_water_volume_flow_rate > 0.0630902 THEN 1 ELSE 0 END
      WHEN pump IS NOT NULL THEN CASE WHEN pump > 0.5 THEN 1 ELSE 0 END
      WHEN operating_status IS NOT NULL THEN CASE WHEN operating_status > 0.05 THEN 1 ELSE 0 END
      ELSE NULL
    END AS proof_on
  FROM h
),
started AS (
  -- #1758 startup holdoff (pandas operational_gate.apply_startup_delay): a sample counts only once the proof has been on
  -- for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of the series counts as a start.
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(proof_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM proof
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN supply_chilled_water_temperature IS NULL OR return_chilled_water_temperature IS NULL THEN 0
      WHEN proof_on IS NULL THEN 0
      WHEN proof_on = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN (return_chilled_water_temperature - supply_chilled_water_temperature) < {{MIN_DT}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
