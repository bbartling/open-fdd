-- Textbook plumbing (textbook_zone_temp_sp_operating).
h AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    h.occupancy_status,
    MAX(CASE WHEN h.occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY h.equipment_id) AS has_occupancy,
    h.zone_air_temperature,
    CASE WHEN h.zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END AS temp_known,
    h.zone_cooling_air_temperature_setpoint,
    h.zone_heating_air_temperature_setpoint,
    h.zone_air_temperature_setpoint
  FROM history h
)
