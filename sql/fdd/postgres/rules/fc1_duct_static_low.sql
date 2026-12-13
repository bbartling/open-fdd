-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc1_duct_static_low.sql — FC1 duct static below SP at full fan + confirm
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_static_pressure,
    discharge_air_static_pressure_setpoint,
    supply_fan_command AS supply_fan_command,
    {{> fan_on_else_null}} AS fan_on,
    -- Match pandas cookbook `_fan()`: prefer supply_fan_operating_status for the "full fan" gate.
    -- Synth-59 AHU_CASE_FC1 has status=1 with cmd=0.6 for most fault hours;
    -- cmd-only gating under-counts (1h vs 40h).
    supply_fan_speed_command AS fan_for_hi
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
      WHEN discharge_air_static_pressure IS NOT NULL AND discharge_air_static_pressure_setpoint IS NOT NULL
       AND discharge_air_static_pressure < discharge_air_static_pressure_setpoint - {{EPS_DSP}}
       AND fan_for_hi >= 100.0 - {{EPS_VFD_SPD}}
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
{{> final_confirmed_proof_active}},
{{> output_gated_cov}}
