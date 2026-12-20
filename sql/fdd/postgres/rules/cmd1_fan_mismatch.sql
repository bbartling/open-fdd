-- CMD-1: Supply fan command vs operating status mismatch
WITH h AS (
  SELECT equipment_id, timestamp_utc,
    supply_fan_command AS fan, supply_fan_operating_status
  FROM history
),
base AS (
  SELECT equipment_id, timestamp_utc,
    CAST(CASE
      WHEN fan IS NULL OR supply_fan_operating_status IS NULL THEN 0
      WHEN (fan > {{FAN_ON_MIN}}) <> (supply_fan_operating_status > {{FAN_ON_MIN}}) THEN 1
      ELSE 0 END AS INT) AS raw_fault
  FROM h
),
{{> textbook_confirm_simple_tail}}
{{> output_simple}}
