-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- econ5_preheat_over.sql — Preheat over-conditioning (matches vibe19 econ5)
-- Target = OAT when OAT > SAT SP; else SAT SP. Fault when preheat exceeds target by ΔT
-- while heating valve is open.
WITH {{> run_proof_rp_fan}},
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    preheat_heating_coil_outlet_air_temperature, discharge_air_temperature_setpoint, outdoor_air_intake_temperature,
    COALESCE(heating_valve_position_command, 0.0) AS htg,
    supply_fan_command,
    supply_fan_operating_status,
    {{> fan_on_else_null}} AS fan_on

  FROM history
),
started AS (
  -- Startup holdoff (#1910, as ECON-3/ECON-4 #1886/#1758 and pandas operational_gate.apply_startup_delay): a sample counts only
  -- once the fan has been on for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of the series
  -- counts as a start.
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN startup_ok = 0 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN preheat_heating_coil_outlet_air_temperature IS NULL OR discharge_air_temperature_setpoint IS NULL OR outdoor_air_intake_temperature IS NULL THEN 0
      WHEN htg > {{HTG_OPEN_MIN}} AND (
        (outdoor_air_intake_temperature > discharge_air_temperature_setpoint AND preheat_heating_coil_outlet_air_temperature - outdoor_air_intake_temperature > {{PREHEAT_OVER}})
        OR (outdoor_air_intake_temperature < discharge_air_temperature_setpoint AND preheat_heating_coil_outlet_air_temperature - discharge_air_temperature_setpoint > {{PREHEAT_OVER}})
      ) THEN 1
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
