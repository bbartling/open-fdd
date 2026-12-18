-- GENERATED COPY of sql/analytics/fragments/bas_vs_web_points_p6.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
paired AS (
  SELECT c.equipment_id, c.t, c.bas, c.web, c.bas - c.web AS d
  FROM carried c
  JOIN pairs p ON p.equipment_id = c.equipment_id
  WHERE c.src = 2 AND c.web IS NOT NULL AND c.t - c.web_t <= p.max_age_ms
)
