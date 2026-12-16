-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- sat_high_fault.sql — FC13 SAT above SP at full cooling + confirm (matches cookbook fc13)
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
    COALESCE(cooling_valve_position_command, 0.0) AS cooling_valve_position_command,
    COALESCE(outdoor_air_intake_damper_position_command, 0.0) AS outdoor_air_intake_damper_position_command,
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
      WHEN COALESCE(mode_stable, 1) = 0 THEN 0
      WHEN discharge_air_temperature IS NOT NULL AND discharge_air_temperature_setpoint IS NOT NULL
       AND cooling_valve_position_command >= {{CLG_FULL_MIN}}
       AND discharge_air_temperature > discharge_air_temperature_setpoint + {{EPS_SAT}}
       AND (outdoor_air_intake_damper_position_command <= {{ECON_MIN_POS}} OR outdoor_air_intake_damper_position_command > {{ECON_FULL_OPEN}})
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
