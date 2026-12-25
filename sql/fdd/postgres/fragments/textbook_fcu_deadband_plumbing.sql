-- FCU-DEADBAND forward hold plumbing.
ordered AS (
  SELECT
    equipment_id,
    zone_cooling_air_temperature_setpoint,
    zone_heating_air_temperature_setpoint,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc)
      - timestamp_utc
    )) AS dt_seconds
  FROM history
),
held AS (
  SELECT
    equipment_id,
    zone_cooling_air_temperature_setpoint,
    zone_heating_air_temperature_setpoint,
    CASE
      WHEN zone_cooling_air_temperature_setpoint IS NULL OR zone_heating_air_temperature_setpoint IS NULL THEN 0.0  -- unknown (ADR-015)
      WHEN dt_seconds IS NULL OR dt_seconds <= 0.0 OR dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0)
      THEN 0.0
      ELSE dt_seconds
    END AS held_seconds
  FROM ordered
)
