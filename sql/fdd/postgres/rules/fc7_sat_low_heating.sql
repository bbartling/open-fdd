-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc7_sat_low_heating.sql — FC7 SAT low while heating at full + confirm
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature,
    discharge_air_temperature_setpoint,
    {{> fan_on_else_null}} AS fan_on,
    COALESCE(heating_valve_position_command, 0.0) AS heating_valve_position_command
  FROM history
),
{{> fan_startup_holdoff}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NOT NULL AND discharge_air_temperature_setpoint IS NOT NULL
       AND discharge_air_temperature < discharge_air_temperature_setpoint - {{EPS_SAT}} AND heating_valve_position_command >= {{HTG_FULL_MIN}}
      THEN 1 ELSE 0 END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
,
{{> output_gated_cov}}
