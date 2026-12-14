-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- ahu_oa_damper_pos.sql — AHU outdoor-air damper command vs feedback (#2002)
WITH normalized AS (
  SELECT equipment_id, timestamp_utc,
    outdoor_air_intake_damper_position_command AS cmd,
    outdoor_air_intake_damper_position AS pos,
    {{> fan_on_else_0}} AS fan_on
  FROM history
), base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE WHEN fan_on = 1 AND cmd IS NOT NULL AND pos IS NOT NULL
      AND CASE WHEN cmd >= pos THEN cmd ELSE pos END >= {{COMMAND_MIN}}
      AND ABS(cmd - pos) > {{POSITION_ERROR}} THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM normalized
), {{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}