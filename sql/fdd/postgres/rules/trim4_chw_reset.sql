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
    CASE
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chilled_water_volume_flow_rate IS NOT NULL THEN CASE WHEN chilled_water_volume_flow_rate > 0.0630902 THEN 1 ELSE 0 END
      WHEN chilled_water_pump_command IS NOT NULL THEN CASE WHEN chilled_water_pump_command > 0.5 THEN 1 ELSE 0 END
      -- #1631: no legacy plant point bound = unknown, not OFF; the resolved operating_status gate above decides
      ELSE NULL
    END AS proof_on
  FROM history
),
started AS (
  -- #1758 startup holdoff (pandas operational_gate.apply_startup_delay): a sample counts only once the plant proof (else
  -- the resolved run proof) has been on for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of
  -- the series counts as a start. No proof at all is unknown, not OFF (#1631).
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(proof_on, CASE WHEN operating_status IS NULL OR operating_status > 0.05 THEN 1 ELSE 0 END))
             OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
),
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
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
