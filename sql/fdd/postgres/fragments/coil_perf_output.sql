-- Coil performance output with assessment metadata ({{> coil_perf_output}}).
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(COALESCE(px.no_pair, 0)) = 1
         OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(COALESCE(px.no_pair, 0)) = 1 THEN 0.0
       ELSE SUM(f.held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(COALESCE(px.no_pair, 0)) = 1 THEN 0.0
       ELSE SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(COALESCE(px.no_pair, 0)) = 1
         OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
                     / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct,
  CASE WHEN MAX(px.assessment) = 'assessed' AND SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN 'no_active_time'
       ELSE MAX(px.assessment) END AS assessment
FROM final f
LEFT JOIN rp rpx ON f.equipment_id = rpx.equipment_id
LEFT JOIN pairs px ON f.equipment_id = px.equipment_id
GROUP BY f.equipment_id;
