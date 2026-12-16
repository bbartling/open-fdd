-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- dmp1_oa_damper_leak.sql — OA damper leakage
WITH {{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    outdoor_air_intake_temperature, mixed_air_temperature,
    outdoor_air_intake_damper_position_command AS oa_d,
    supply_fan_command,
    supply_fan_operating_status,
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
      WHEN oa_d IS NULL OR outdoor_air_intake_temperature IS NULL OR mixed_air_temperature IS NULL THEN 0
      WHEN oa_d <= 5.0 AND ABS(mixed_air_temperature - outdoor_air_intake_temperature) < {{LEAK_DELTA}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
