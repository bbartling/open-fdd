-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- vav_reheat_leak.sql — Reheat valve leaking (shut valve, air still warms)
-- Leaking valve, terminal-unit heating coil: the heating valve command is at or below its inactive ceiling, the box has
-- airflow, and the discharge air is still warmer than the inlet air by more than the tolerance. Same structure, gating and
-- confirm time as FC15 and FCU-VALVE-PASS-HTG. An unbound or NULL valve, temperature or airflow is unknown, not a fault:
-- the sample is not assessed.
-- #2008 Option A: a required role NULL on every row of the equipment is the run-proof skip shape (fault_hours NULL, covered_hours 0).
-- Per-sample missing airflow still reads as COALESCE(..., 0); a whole-equipment NULL airflow does not.
WITH rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    terminal_unit_discharge_air_temperature, terminal_unit_inlet_air_temperature, discharge_air_volume_flow_rate,
    terminal_unit_heating_valve_position_command AS rh,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN rh IS NULL OR terminal_unit_discharge_air_temperature IS NULL OR terminal_unit_inlet_air_temperature IS NULL THEN 0
      WHEN COALESCE(discharge_air_volume_flow_rate, 0) > {{FLOW_ON_MIN}}
       AND rh <= {{HTG_INACTIVE_MAX}}
       AND (terminal_unit_discharge_air_temperature - terminal_unit_inlet_air_temperature) > {{EPS_RISE}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault,
    -- #1631: proven-on (the run-proof gate passes) time is the fault_pct denominator (active_hours)
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed_proof_active}}
{{> output_gated}}
