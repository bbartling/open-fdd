-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- ahu_satdev.sql — SAT deviation from setpoint (fan_running + confirm)
-- Gate: fan-on from supply_fan_operating_status then supply_fan_command. A sample with neither is UNKNOWN (NULL, #1916):
-- not on and not assessed (do not ELSE 1 / COALESCE to on — that invents on-hours); with neither point bound at all the
-- equipment is skipped (see rp).
-- Quality (#1253): SQL does NOT apply open_fdd.quality OUT_OF_RANGE/sentinel
-- nulling. Pandas SQL parity must use quality=False; run_rule(quality=True) is
-- a different surface.
WITH {{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature,
    discharge_air_temperature_setpoint,
    supply_fan_command,
    supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on
  FROM history
),
{{> fan_startup_holdoff}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NULL OR discharge_air_temperature_setpoint IS NULL THEN 0
      WHEN ABS(discharge_air_temperature - discharge_air_temperature_setpoint) > {{SAT_DEV_ERR}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM started
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
