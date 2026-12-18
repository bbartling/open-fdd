-- SV-STALE: missing data when a series has no valid sample for longer than stale_after_hours.
-- Expected series come from sweep_series when the caller fetched them; no value test and no run-proof gate.
-- Window start, samples, and window end split into intervals.
-- Fault time starts stale_after_hours after the beginning of a long gap.
WITH {{> textbook_sv_stale_plumbing}}, {{> textbook_sv_stale_scored}}
SELECT e.equipment_id, e.series_id, e.sensor_role,
  CASE WHEN COALESCE(scored.covered_hours, 0.0) > 0 THEN COALESCE(scored.fault_hours, 0.0) ELSE NULL END AS fault_hours,
  COALESCE(scored.covered_hours, 0.0) AS covered_hours
FROM expected e
LEFT JOIN scored ON scored.equipment_id = e.equipment_id AND scored.series_id = e.series_id AND scored.sensor_role = e.sensor_role
ORDER BY e.equipment_id, e.series_id;
