-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- ahu_ducthi.sql — Duct static pressure high
-- Equation: static > SP + DUCT_HIGH_MARGIN.
-- Gate: fan-on from supply_fan_operating_status then supply_fan_command. Missing fan stays NULL
-- (do not ELSE 1). Pressure-on substitutes only when fan proof is absent,
-- never when status/cmd is proven 0 (frozen overnight static).
WITH h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    discharge_air_static_pressure, discharge_air_static_pressure_setpoint,
    supply_fan_command AS fan,
    {{> fan_on_else_null}} AS fan_on
  FROM history
),
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN discharge_air_static_pressure IS NULL OR discharge_air_static_pressure_setpoint IS NULL THEN 0
      WHEN fan_on = 0 THEN 0
      WHEN fan_on = 1 AND discharge_air_static_pressure > discharge_air_static_pressure_setpoint + {{DUCT_HIGH_MARGIN}} THEN 1
      WHEN fan_on IS NULL
           AND ABS(discharge_air_static_pressure) > {{PRESSURE_ON_MIN}}
           AND discharge_air_static_pressure > discharge_air_static_pressure_setpoint + {{DUCT_HIGH_MARGIN}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}
