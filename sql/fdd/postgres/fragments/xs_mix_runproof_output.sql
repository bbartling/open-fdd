-- XS-MIX output with skip, active_hours, and assessment (requires prior final CTE).
SELECT
  f.equipment_id,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1
         OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       WHEN MAX(f.assessment) = 'assessed'
       THEN SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 ELSE NULL END AS fault_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       WHEN MAX(f.assessment) = 'assessed' THEN SUM(f.held_seconds) / 3600.0 ELSE 0.0 END AS covered_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1 THEN 0.0
       WHEN MAX(f.assessment) = 'assessed'
       THEN SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) / 3600.0 ELSE 0.0 END AS active_hours,
  CASE WHEN MAX(COALESCE(sk.skip_equipment, 0)) = 1
         OR SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN NULL
       WHEN MAX(f.assessment) = 'assessed'
       THEN COALESCE(100.0 * SUM(CASE WHEN f.confirmed = 1 THEN f.held_seconds ELSE 0.0 END)
                     / NULLIF(SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END), 0.0), 0.0)
       ELSE NULL END AS fault_pct,
  CASE WHEN MAX(f.assessment) = 'assessed' AND SUM(CASE WHEN f.proof_active = 1 THEN f.held_seconds ELSE 0.0 END) = 0.0 THEN 'no_active_time'
       ELSE MAX(f.assessment) END AS assessment
FROM final f
LEFT JOIN skip sk ON f.equipment_id = sk.equipment_id
GROUP BY f.equipment_id;
