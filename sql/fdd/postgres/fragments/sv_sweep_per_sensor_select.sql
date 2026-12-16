-- Per-sensor SV sweep output SELECT ({{> sv_sweep_per_sensor_select}}).
-- Requires rp, sensor_series, scored CTEs.
SELECT ss.equipment_id, ss.series_id, ss.sensor_role,
  CASE WHEN COALESCE((SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = ss.equipment_id), CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 THEN 1 ELSE 0 END) = 1 THEN NULL ELSE CASE WHEN COALESCE(scored.covered_hours, 0.0) > 0 THEN COALESCE(scored.fault_hours, 0.0) ELSE NULL END END AS fault_hours,
  CASE WHEN COALESCE((SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = ss.equipment_id), CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 THEN 1 ELSE 0 END) = 1 THEN 0.0 ELSE COALESCE(scored.covered_hours, 0.0) END AS covered_hours
FROM sensor_series ss
LEFT JOIN scored USING (equipment_id, series_id, sensor_role)
ORDER BY ss.equipment_id, ss.series_id;
