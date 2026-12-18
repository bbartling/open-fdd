-- ZONE-COMFORT-PCT: Share of time inside comfort band
WITH {{> textbook_zone_comfort_pct_body}}
SELECT
  equipment_id,
  100.0 * SUM(CASE
    WHEN zone_air_temperature >= {{ZONE_T_LO}} AND zone_air_temperature <= {{ZONE_T_HI}} THEN held_seconds
    ELSE 0.0
  END) / NULLIF(SUM(held_seconds), 0.0) AS comfort_pct
FROM held
GROUP BY equipment_id;
