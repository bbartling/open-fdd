-- Gated output with fan-on + mode-on coverage floor (FC4 family).
-- Under the floor, or without one judged second in operation, there is no result (NULL): never a measured zero.
cov AS (
  SELECT equipment_id,
    100.0 * AVG(CAST(CASE WHEN COALESCE(fan_on, 0) = 1 AND mode_known = 1 AND mode_on = 1 THEN 1 ELSE 0 END AS DOUBLE PRECISION)) AS cov_pct
  FROM h
  GROUP BY equipment_id
)
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1
            OR MAX(c.cov_pct) < {{MINIMUM_ACTIVE_COVERAGE_PCT}} OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0 ELSE SUM(f.held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0 ELSE SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1 OR MAX(COALESCE(sk.skip_equipment, 0)) = 1
            OR MAX(c.cov_pct) < {{MINIMUM_ACTIVE_COVERAGE_PCT}} OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct
FROM final f
LEFT JOIN cov c ON f.equipment_id = c.equipment_id
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
LEFT JOIN rp rpx ON f.equipment_id = rpx.equipment_id
GROUP BY f.equipment_id;
