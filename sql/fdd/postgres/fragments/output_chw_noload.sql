-- CHW-NOLOAD-1 aggregate with load-satisfaction skip status ({{> output_chw_noload}}).
SELECT
  equipment_id,
  CASE WHEN SUM(held_seconds) > 0.0 THEN SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct,
  CASE
    WHEN MAX(sat_present) = 0 THEN 'SKIPPED_MISSING_ROLES'
    WHEN SUM(held_seconds) = 0.0 THEN 'NOT_ASSESSED'
    WHEN SUM(confirmed) > 0 THEN 'FAULT'
    ELSE 'PASS'
  END AS status
FROM final
GROUP BY equipment_id;
