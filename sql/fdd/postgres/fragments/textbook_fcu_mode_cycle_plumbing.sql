-- FCU-MODE-CYCLE transition plumbing.
modes AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CASE
      -- a silent command is unknown, not "off": it cannot start or end a mode
      WHEN cooling_valve_position_command IS NULL OR heating_valve_position_command IS NULL THEN NULL
      WHEN cooling_valve_position_command > {{MODE_VALVE_MIN}} THEN -1
      WHEN heating_valve_position_command > {{MODE_VALVE_MIN}} THEN 1
      ELSE 0
    END AS mode,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
      - timestamp_utc
    )) AS dt_seconds
  FROM history
),
held AS (
  SELECT
    equipment_id,
    timestamp_utc,
    mode,
    CASE
      WHEN dt_seconds IS NULL OR dt_seconds <= 0.0 OR dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE dt_seconds
    END AS held_seconds
  FROM modes
),
changes AS (
  SELECT
    equipment_id,
    timestamp_utc,
    held_seconds,
    CASE
      WHEN LAG(mode) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) IS NOT NULL
       AND mode <> LAG(mode) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
      THEN 1 ELSE 0
    END AS changed
  FROM held
  WHERE mode <> 0
),
cumulative AS (
  SELECT
    equipment_id,
    held_seconds,
    SUM(changed) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS change_count
  FROM changes
)
