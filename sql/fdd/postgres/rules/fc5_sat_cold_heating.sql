-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fc5_sat_cold_heating.sql — SAT cold when heating commanded (GL36 D)
WITH {{> run_proof_rp_fan}},
-- #1631: require_run_proof = 0 switches off only the resolved run-proof gate; the rule keeps its own fan condition,
-- fan-restart holdoff and active-coverage floor (as pandas: the operational gate is not the run-proof gate).
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    discharge_air_temperature, mixed_air_temperature,
    heating_valve_position_command AS htg,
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
      WHEN startup_ok = 0 THEN 0
      WHEN discharge_air_temperature IS NULL OR mixed_air_temperature IS NULL OR htg IS NULL THEN 0
      -- #1642: the fan is the status when bound, else the command (fan_on above), as pandas _fan; never the command
      -- alone, which reads a running fan with a zero command as off
      WHEN fan_on = 1 AND htg > {{HTG_ON_MIN}}
       AND (discharge_air_temperature + {{EPS_SAT}}) <= (mixed_air_temperature - {{EPS_MAT}} + {{DELTA_SUPPLY_FAN}}) THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN fan_on IS NULL THEN 0 WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM (
  SELECT h.*,
    {{> mode_stable}} AS mode_stable,
    -- #1758 startup holdoff (pandas operational_gate.apply_startup_delay): the fan on for STARTUP_DELAY_ROWS samples in
    -- a row, this one included; unlike the restart check above, the first sample of the series counts as a start.
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
) h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
,
{{> output_gated_cov}}
