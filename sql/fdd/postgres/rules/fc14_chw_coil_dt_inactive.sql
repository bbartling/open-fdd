-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc14_chw_coil_dt_inactive.sql — CHW coil ΔT when inactive (GL36 L)
-- Dedicated coil temperatures only: with either one unbound the rule is not assessed (as pandas and FC15; MAT/SAT is not the coil's air).
-- A temperature DROP across the coil (entering above leaving, the GL36 FC14 direction) while the coil should be inactive:
-- the economizer state (OA damper above its minimum) or heating on with the fan running, in both with the cooling valve
-- below the inactive ceiling (GL36 OS#1: cooling off). Each sensor error has its own key (eps_ccet, eps_cclt), as pandas (#1914).
-- #2008 Option A: a required role NULL on every row of the equipment is the run-proof skip shape (fault_hours NULL, covered_hours 0).
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    cooling_coil_inlet_air_temperature AS enter_t,
    cooling_coil_outlet_air_temperature AS leave_t,
    COALESCE(cooling_valve_position_command, 0.0) AS clg,
    COALESCE(outdoor_air_intake_damper_position_command, 0.0) AS oa_d,
    COALESCE(heating_valve_position_command, 0.0) AS htg,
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
      WHEN enter_t IS NULL OR leave_t IS NULL THEN 0
      WHEN NOT (clg < {{CLG_INACTIVE_MAX}} AND (oa_d > {{ECON_MIN_POS}} OR htg > {{HTG_ON_MIN}})) THEN 0
      WHEN enter_t - leave_t >= SQRT({{EPS_CCET}} * {{EPS_CCET}} + {{EPS_CCLT}} * {{EPS_CCLT}}) + {{DELTA_SUPPLY_FAN}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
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
{{> final_confirmed_proof_active}},
{{> output_gated_cov}}
