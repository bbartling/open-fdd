-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- fcu_co2_damper.sql — first-class FCU screening rule
WITH normalized AS (
  SELECT equipment_id, timestamp_utc, discharge_air_temperature, zone_air_temperature, zone_air_co2,
    heating_valve_position_command AS htg,
    cooling_valve_position_command AS clg,
    damper_position_command AS dcmd,
    damper_position AS dpos,
    {{> fan_on_else_0}} AS fan_on
  FROM history
), base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE WHEN fan_on = 1 AND zone_air_co2 IS NOT NULL AND zone_air_co2 > {{CO2_HIGH_PPM}} AND zone_air_co2 >= 300.0 AND dcmd IS NOT NULL AND dcmd < {{DAMPER_LOW}} THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM normalized
), {{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}
