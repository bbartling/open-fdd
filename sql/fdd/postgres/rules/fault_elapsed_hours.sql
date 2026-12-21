-- FAULT-ELAPSED-HOURS: out-of-band zone temperature elapsed rollup (SI degC).
WITH {{> textbook_fault_elapsed_hold}}
SELECT
  equipment_id,
  CASE WHEN SUM(held_seconds) <= 0.0 THEN NULL
       ELSE SUM(CASE WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN 1 ELSE 0 END)
  END AS fault_samples,
  CASE WHEN SUM(held_seconds) <= 0.0 THEN NULL
       ELSE SUM(CASE
         WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN held_seconds
         ELSE 0.0
       END) / 3600.0
  END AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  CASE WHEN SUM(held_seconds) <= 0.0 THEN NULL
       ELSE 100.0 * SUM(CASE
         WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN held_seconds
         ELSE 0.0
       END) / NULLIF(SUM(held_seconds), 0.0)
  END AS fault_pct
FROM held
GROUP BY equipment_id;
