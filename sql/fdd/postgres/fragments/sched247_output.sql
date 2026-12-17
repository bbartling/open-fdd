-- SCHED-247 equipment-level output ({{> sched247_output}}). Requires verdict and final CTEs.
SELECT
  v.equipment_id,
  CASE WHEN v.assessment = 'assessed' THEN t.fault_seconds / 3600.0 END AS fault_hours,
  (v.on_seconds + v.off_seconds) / 3600.0 AS covered_hours,
  CASE WHEN v.assessment = 'assessed'
    THEN 100.0 * t.fault_seconds / NULLIF(v.on_seconds + v.off_seconds, 0.0) END AS fault_pct,
  v.window_seconds / 3600.0 AS window_hours,
  v.on_seconds / 3600.0 AS proven_on_hours,
  v.off_seconds / 3600.0 AS proven_off_hours,
  CASE WHEN v.window_seconds - v.on_seconds - v.off_seconds > 0.0
    THEN (v.window_seconds - v.on_seconds - v.off_seconds) / 3600.0 ELSE 0.0 END AS unknown_hours,
  v.assessment
FROM verdict v
JOIN (
  SELECT equipment_id, SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) AS fault_seconds
  FROM final
  GROUP BY equipment_id
) t ON t.equipment_id = v.equipment_id;
