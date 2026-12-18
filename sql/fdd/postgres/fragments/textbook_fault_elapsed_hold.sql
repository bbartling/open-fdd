-- Forward hold on zone_air_temperature samples ({{> textbook_fault_elapsed_hold}}).
ordered AS (
  SELECT
    equipment_id,
    zone_air_temperature,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
      - timestamp_utc
    )) AS dt_seconds
  FROM history
  WHERE zone_air_temperature IS NOT NULL
),
held AS (
  SELECT
    equipment_id,
    zone_air_temperature,
    CASE
      WHEN dt_seconds IS NULL OR dt_seconds <= 0.0 OR dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE dt_seconds
    END AS held_seconds
  FROM ordered
)
