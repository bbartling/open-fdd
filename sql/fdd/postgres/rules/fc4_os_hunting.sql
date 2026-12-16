-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc4_os_hunting.sql — PID hunting (operating-state oscillation), GL36 fault 4
-- ΔOS > ΔOSmax per clock hour when any operating state is entered too often.
WITH {{> run_proof_rp_fan}},
{{> mode_hold_asof}},
h AS (
  SELECT
    history.equipment_id,
    history.timestamp_utc,
    history.operating_status,
    outdoor_air_intake_damper_position_command AS oa_d,
    cooling_valve_position_command AS clg,
    heating_valve_position_command AS htg,
    mode_asof.mode_known,
    mode_asof.mode_on,
    {{> fan_on_else_null}} AS fan_on
  FROM history
  LEFT JOIN mode_asof ON mode_asof.equipment_id = history.equipment_id AND mode_asof.timestamp_utc = history.timestamp_utc
),
{{> fc4_os_hourly_chain}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN mode_known = 0 THEN 0
      WHEN mode_on = 0 THEN 0
      WHEN entries_min_oa > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_econ > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_econ_mech > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_mech > {{DELTA_OS_MAX}} THEN 1
      WHEN entries_htg > {{DELTA_OS_MAX}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    mode_known,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM hourly
),
{{> elapsed_hold_mode_unknown}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}},
{{> output_gated_cov_mode_loop}}
