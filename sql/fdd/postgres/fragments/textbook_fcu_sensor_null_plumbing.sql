-- FCU-SENSOR-NULL eligibility plumbing.
ordered AS (
  SELECT
    equipment_id,
    zone_air_temperature_setpoint,
    zone_air_temperature,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
      - timestamp_utc
    )) AS dt_seconds
  FROM history
),
held AS (
  SELECT
    equipment_id,
    zone_air_temperature_setpoint,
    zone_air_temperature,
    CASE
      WHEN dt_seconds IS NULL OR dt_seconds <= 0.0 OR dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE dt_seconds
    END AS held_seconds
  FROM ordered
),
coverage AS (
  SELECT
    equipment_id,
    SUM(CASE WHEN zone_air_temperature_setpoint IS NOT NULL THEN held_seconds ELSE 0.0 END) AS eligible_seconds,
    SUM(CASE
      WHEN zone_air_temperature_setpoint IS NOT NULL AND zone_air_temperature IS NULL THEN held_seconds
      ELSE 0.0
    END) AS null_seconds
  FROM held
  GROUP BY equipment_id
)
