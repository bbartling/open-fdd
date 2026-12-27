-- Textbook plumbing (textbook_zone_temp_sp_operating).
mapped AS (
  SELECT equipment_id, COUNT(*) AS n_points FROM input_point
  WHERE role IN ('zone_cooling_air_temperature_setpoint', 'zone_heating_air_temperature_setpoint', 'zone_air_temperature_setpoint')
  GROUP BY equipment_id
),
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
    h.zone_air_temperature_setpoint,
    -- a setpoint is bound (it has samples, or the host maps a point to it), and none has a value on this row
    CASE WHEN COALESCE(h.zone_cooling_air_temperature_setpoint, h.zone_heating_air_temperature_setpoint, h.zone_air_temperature_setpoint) IS NULL
      AND (COUNT(COALESCE(h.zone_cooling_air_temperature_setpoint, h.zone_heating_air_temperature_setpoint, h.zone_air_temperature_setpoint))
        OVER (PARTITION BY h.equipment_id) > 0 OR mapped.n_points > 0) THEN 1 ELSE 0 END AS setpoint_unknown
  FROM history h LEFT JOIN mapped ON mapped.equipment_id = h.equipment_id
)
