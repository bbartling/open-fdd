-- GENERATED COPY of sql/analytics/bas_vs_web_points.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- BAS vs web OAT: one paired sample row per equipment (chart points).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> bas_vs_web_points_carry_chain }},
paired AS (
  SELECT c.equipment_id, c.t, c.bas, c.web, c.bas - c.web AS d
  FROM carried c
  JOIN pairs p ON p.equipment_id = c.equipment_id
  WHERE c.src = 2 AND c.web IS NOT NULL AND c.t - c.web_t <= p.max_age_ms
)
SELECT equipment_id, t, bas, web, d
FROM paired
ORDER BY equipment_id, t
