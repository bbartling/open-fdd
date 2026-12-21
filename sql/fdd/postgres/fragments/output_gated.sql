-- Gated output with active_hours (TRIM / VAV leak family). No coverage floor.
-- Skip when rp.no_run_proof = 1 or skip.skip_equipment = 1 (#2008 Option A).
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       WHEN SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       ELSE SUM(f.held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       ELSE SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN NULL
       WHEN SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct
FROM final f
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
LEFT JOIN rp rpx ON f.equipment_id = rpx.equipment_id
GROUP BY f.equipment_id;
