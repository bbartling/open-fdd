-- FCU-MODE-CYCLE: heat/cool mode cycling
WITH {{> textbook_fcu_mode_cycle_plumbing}}
SELECT
  equipment_id,
  SUM(CASE WHEN change_count >= {{MODE_CHANGES}} THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
  SUM(held_seconds) / 3600.0 AS covered_hours,
  100.0 * SUM(CASE WHEN change_count >= {{MODE_CHANGES}} THEN held_seconds ELSE 0.0 END)
    / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
FROM cumulative
GROUP BY equipment_id;
