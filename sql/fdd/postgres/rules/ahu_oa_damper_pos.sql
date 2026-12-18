-- AHU-OA-DMP-POS: Outdoor-air damper command vs feedback
WITH {{> run_proof_rp_fan}},
normalized AS (
  SELECT equipment_id, timestamp_utc,
    outdoor_air_intake_damper_position_command AS cmd, outdoor_air_intake_damper_position AS pos,
    {{> fan_on_else_null}} AS fan_on
  FROM history
),
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN cmd IS NOT NULL AND pos IS NOT NULL
        AND CASE WHEN cmd >= pos THEN cmd ELSE pos END >= {{COMMAND_MIN}}
        AND ABS(cmd - pos) > {{POSITION_ERROR}} THEN 1
      ELSE 0 END AS INT) AS raw_fault
  FROM normalized
),
{{> textbook_confirm_simple_tail}}
{{> output_simple_rp_fan}}
