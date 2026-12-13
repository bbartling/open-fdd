-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc15_hw_coil_dt_inactive.sql — HW coil ΔT when inactive (GL36 M)
-- A temperature RISE across the coil (leaving above entering) while the coil should be inactive: the economizer state
-- (OA damper above its minimum, cooling below the inactive ceiling), mechanical cooling (cooling on, damper at its
-- minimum) or economizer plus cooling (cooling on, damper above full). An open heating valve is an active coil: no fault.
-- HW coil temps only. Mixed air and discharge air are not substitutes: a gas
-- burner with no hot-water coil is not applicable (required coil roles). An unbound or NULL heating valve is unknown, not
-- closed: the coil's state cannot be told, so the sample is not assessed (#1955).
-- #2008 Option A: a required role NULL on every row of the equipment is the run-proof skip shape (fault_hours NULL, covered_hours 0).
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    heating_coil_inlet_air_temperature AS enter_t,
    heating_coil_outlet_air_temperature AS leave_t,
    COALESCE(outdoor_air_intake_damper_position_command, 0.0) AS econ,
    heating_valve_position_command AS htg,
    COALESCE(cooling_valve_position_command, 0.0) AS clg,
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
      WHEN htg IS NULL THEN 0
      WHEN htg > {{HTG_ON_MIN}} THEN 0
      WHEN NOT ((econ > {{ECON_MIN_POS}} AND clg < {{CLG_INACTIVE_MAX}})
             OR (clg > {{CLG_ON_MIN}} AND econ <= {{ECON_MIN_POS}})
             OR (clg > {{CLG_ON_MIN}} AND econ > {{ECON_FULL_OPEN}})) THEN 0
      WHEN leave_t - enter_t >= SQRT({{EPS_HCET}} * {{EPS_HCET}} + {{EPS_HCLT}} * {{EPS_HCLT}}) + {{DELTA_SUPPLY_FAN}} THEN 1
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
