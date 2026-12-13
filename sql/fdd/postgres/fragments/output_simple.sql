-- Simple output SELECT from final (fault_hours, covered_hours, fault_pct).
-- Screening rules (FCU-DAMPER-POS and peers). No skip gate today; #2008 Option A adds the
-- required-role-all-null skip here (fault_hours NULL, covered_hours 0), same shape as run-proof.
SELECT
  equipment_id,
  SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM final
GROUP BY equipment_id;
