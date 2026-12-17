-- SHORT-CYCLE equipment assessment and hour rollup ({{> short_cycle_output}}).
SELECT
  p.equipment_id,
  CASE WHEN p.proof_kind = 0 OR COALESCE(a.covered_s, 0.0) <= 0.0 THEN NULL ELSE CAST(a.fault_s / 3600.0 AS DOUBLE PRECISION) END AS fault_hours,
  CASE WHEN p.proof_kind = 0 OR COALESCE(a.covered_s, 0.0) <= 0.0 THEN 0.0 ELSE CAST(a.covered_s / 3600.0 AS DOUBLE PRECISION) END AS covered_hours,
  CASE WHEN p.proof_kind = 0 OR COALESCE(a.covered_s, 0.0) <= 0.0 THEN NULL ELSE CAST(100.0 * a.fault_s / a.covered_s AS DOUBLE PRECISION) END AS fault_pct,
  CASE
    WHEN p.proof_kind = 0 THEN 'no_run_status'
    WHEN COALESCE(a.covered_s, 0.0) <= 0.0 THEN 'insufficient_trend'
    WHEN a.floor_fault = 1 THEN 'coarse_floor'
    ELSE 'assessed'
  END AS assessment
FROM pick p
LEFT JOIN (
  SELECT
    equipment_id,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) AS fault_s,
    SUM(held_seconds) AS covered_s,
    MAX(CASE WHEN floor_fault = 1 AND held_seconds > 0.0 THEN 1 ELSE 0 END) AS floor_fault
  FROM final
  GROUP BY equipment_id
) a ON a.equipment_id = p.equipment_id;
