-- SV-STALE per-series SELECT ({{> sv_stale_select}}). Requires expected and scored CTEs.
SELECT e.equipment_id, e.series_id, e.sensor_role,
  CASE WHEN COALESCE(scored.covered_hours, 0.0) > 0 THEN COALESCE(scored.fault_hours, 0.0) ELSE NULL END AS fault_hours,
  COALESCE(scored.covered_hours, 0.0) AS covered_hours
FROM expected e
LEFT JOIN scored ON scored.equipment_id = e.equipment_id AND scored.series_id = e.series_id
ORDER BY e.equipment_id, e.series_id;
