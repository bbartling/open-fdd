-- FILTER-LOAD gated output with assessment metadata ({{> filter_load_output}}).
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed'
         OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS fault_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed' THEN 0.0
       ELSE SUM(f.held_seconds) / 3600.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed' THEN 0.0
       ELSE SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 END AS active_hours,
  CASE WHEN MAX(COALESCE(rpx.no_run_proof, 0)) = 1
         OR MAX(ax.assessment) <> 'assessed'
         OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       ELSE COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
                     / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0) END AS fault_pct,
  CASE WHEN MAX(ax.assessment) = 'assessed' AND SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN 'no_active_time'
       ELSE MAX(ax.assessment) END AS assessment,
  MAX(ax.path) AS filter_path
FROM final f
LEFT JOIN rp rpx ON f.equipment_id = rpx.equipment_id
LEFT JOIN assess ax ON f.equipment_id = ax.equipment_id
GROUP BY f.equipment_id;
