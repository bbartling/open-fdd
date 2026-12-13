-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- economizer_fault.sql — ECON-2 economizing when outdoor unfavorable + confirm
-- CAST DOUBLE. outdoor_air_intake_damper_position_command is a fraction 0-1 (input_contract.sql): a 20 % minimum OA position arrives as 0.20
-- and does not fire vs ECON2_DAMPER 0.42. No magnitude guess.
-- Pandas econ2 has no fan gate.
WITH {{> run_proof_rp_status}},
base AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN outdoor_air_intake_temperature IS NOT NULL AND outdoor_air_intake_damper_position_command IS NOT NULL
       AND CAST(outdoor_air_intake_temperature AS DOUBLE PRECISION) > {{ECON2_OAT_HI}}
       AND CAST(outdoor_air_intake_damper_position_command AS DOUBLE PRECISION) > {{ECON2_DAMPER}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM history
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
