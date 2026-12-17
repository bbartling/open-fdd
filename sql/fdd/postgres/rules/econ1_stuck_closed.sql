-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- econ1_stuck_closed.sql — ECON-1 economizer stuck closed
-- CAST DOUBLE. supply_fan_command is a fraction 0-1 and outdoor_air_intake_damper_position_command is PERCENT (input_contract.sql), no magnitude guess.
-- Pandas _fan is the status first, then the command (the shared fan-on test, FAN_ON_MIN).
WITH {{> run_proof_rp_fan}},
h AS (
  -- Fan on as pandas _fan: the status first, else the command, each above FAN_ON_MIN, else off (#1910, #1916).
  SELECT
    *,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN CAST(supply_fan_operating_status AS DOUBLE PRECISION) > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN CAST(supply_fan_command AS DOUBLE PRECISION) > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE NULL
    END AS fan_on
  FROM history
),
{{> fan_startup_holdoff}},
base AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN outdoor_air_intake_damper_position_command IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL
       AND CAST(outdoor_air_intake_damper_position_command AS DOUBLE PRECISION) < {{ECON1_DAMPER_MAX}}
       AND CAST(outdoor_air_intake_temperature AS DOUBLE PRECISION) > {{ECON1_OAT_MIN}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
