-- Textbook plumbing (textbook_zone_co2_operating).
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    zone_air_co2,
    CASE WHEN zone_air_co2 IS NOT NULL THEN 1 ELSE 0 END AS co2_known,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id) AS has_occupancy,
    CAST(CASE WHEN zone_air_co2 > {{CO2_HIGH_PPM}} THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM history
)
