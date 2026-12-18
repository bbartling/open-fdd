-- Textbook plumbing (textbook_zone_rh_operating).
j AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    COALESCE(zone_air_relative_humidity, return_air_relative_humidity) AS rh,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id) AS has_occupancy,
    CASE
      WHEN zone_air_relative_humidity IS NOT NULL THEN 1
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 0
    END AS judged,
    CASE
      WHEN COALESCE(zone_air_relative_humidity, return_air_relative_humidity) IS NOT NULL
       AND (zone_air_relative_humidity IS NOT NULL
         OR supply_fan_operating_status IS NOT NULL
         OR supply_fan_command IS NOT NULL)
      THEN 1 ELSE 0
    END AS assessed
  FROM history
),
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    occupancy_status,
    has_occupancy,
    assessed,
    CAST(CASE WHEN judged = 1 AND (rh < {{RH_LO}} OR rh > {{RH_HI}}) THEN 1 ELSE 0 END AS INT) AS band_fault
  FROM j
)
