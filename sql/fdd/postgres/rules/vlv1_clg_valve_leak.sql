-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vlv1_clg_valve_leak.sql — Cooling valve leakage
WITH {{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature, discharge_air_temperature_setpoint, mixed_air_temperature,
    cooling_valve_position_command AS clg,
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
      WHEN clg IS NULL OR discharge_air_temperature IS NULL THEN 0
      WHEN clg <= 5.0 AND (
        (discharge_air_temperature_setpoint IS NOT NULL AND discharge_air_temperature < discharge_air_temperature_setpoint - {{SAT_ERR}})
        OR (mixed_air_temperature IS NOT NULL AND discharge_air_temperature < mixed_air_temperature - {{MAT_LEAK_DELTA}})
      ) THEN 1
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
