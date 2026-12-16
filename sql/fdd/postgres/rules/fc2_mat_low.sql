-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc2_mat_low.sql — FC2 mixed air below envelope + confirm (600s default)
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    mixed_air_temperature,
    outdoor_air_intake_temperature,
    return_air_temperature,
    COALESCE(COALESCE(supply_fan_command, 0.0), 0.0) AS fan,
        {{> fan_on_else_null}} AS fan_on

  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN mixed_air_temperature IS NOT NULL AND outdoor_air_intake_temperature IS NOT NULL AND return_air_temperature IS NOT NULL
       AND (mixed_air_temperature + {{EPS_MAT}}) < (CASE WHEN (return_air_temperature - {{EPS_RAT}}) < (outdoor_air_intake_temperature - {{EPS_OAT}}) THEN return_air_temperature - {{EPS_RAT}} ELSE outdoor_air_intake_temperature - {{EPS_OAT}} END)
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM (
  SELECT h.*,
    {{> mode_stable}} AS mode_stable
  FROM h
) h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
,
{{> output_gated_cov}}
