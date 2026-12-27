-- FCU-DAMPER-POS: damper tracking error
WITH {{> textbook_fcu_inputs}},
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN fan_on = 1 AND dcmd IS NOT NULL AND dpos IS NOT NULL
       AND dcmd >= {{COMMAND_MIN}} AND dcmd - dpos > {{POSITION_ERROR}} THEN 1 ELSE 0 END AS INT) AS raw_fault
  FROM normalized
),
{{> textbook_confirm_simple_tail}}
{{> output_simple}}
