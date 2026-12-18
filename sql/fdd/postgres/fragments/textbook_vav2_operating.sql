-- Textbook plumbing (textbook_vav2_operating).
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    zone_air_temperature,
    occupancy_status,
    CAST(CASE
      WHEN occupancy_status IS NULL THEN 0
      WHEN (
        LOWER(trim(CAST(occupancy_status AS VARCHAR))) IN
          ('unoccupied','unocc','off','false','night','standby','setback','0','0.0','no')
        OR (
          fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL
          AND fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) <= 0.05
        )
      )
       AND zone_air_temperature IS NOT NULL AND zone_air_temperature > {{SETBACK_HI}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM history
)
