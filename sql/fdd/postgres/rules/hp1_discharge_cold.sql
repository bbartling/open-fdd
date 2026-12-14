-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- hp1_discharge_cold.sql — Discharge cold when heating
WITH {{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature, zone_air_temperature,
    -- #1642: the fan is the status when bound, else the command, as pandas _fan (never the command alone)
    {{> fan_on_else_null}} AS fan_on,
    compressor_operating_status,
    supply_fan_operating_status,
    CASE
      WHEN compressor_operating_status IS NOT NULL THEN CASE WHEN compressor_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS proof_on

  FROM history
),
started AS (
  -- #1758 startup holdoff (pandas operational_gate.apply_startup_delay): a sample counts only once the compressor proof has
  -- been on for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of the series counts as a start.
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(proof_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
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
      WHEN COALESCE(proof_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NULL OR zone_air_temperature IS NULL THEN 0
      WHEN fan_on = 1 AND zone_air_temperature < {{ZONE_COLD}} AND discharge_air_temperature < {{MIN_SAT}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
