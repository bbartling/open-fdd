-- FAULT-ELAPSED-HOURS: out-of-band zone temperature elapsed rollup (SI degC).
WITH {{> textbook_fault_elapsed_hold}},
agg AS (
  SELECT equipment_id,
    SUM(CASE WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN 1 ELSE 0 END) AS fault_samples,
    SUM(CASE WHEN zone_air_temperature < {{ZONE_T_LO}} OR zone_air_temperature > {{ZONE_T_HI}} THEN held_seconds ELSE 0.0 END) AS fault_sec,
    SUM(held_seconds) AS cov_sec
  FROM held
  GROUP BY equipment_id
)
SELECT equipment_id,
  CASE WHEN cov_sec <= 0.0 THEN NULL ELSE fault_samples END AS fault_samples,
  CASE WHEN cov_sec <= 0.0 THEN NULL ELSE fault_sec / 3600.0 END AS fault_hours,
  cov_sec / 3600.0 AS covered_hours,
  CASE WHEN cov_sec <= 0.0 THEN NULL ELSE 100.0 * fault_sec / NULLIF(cov_sec, 0.0) END AS fault_pct
FROM agg;
