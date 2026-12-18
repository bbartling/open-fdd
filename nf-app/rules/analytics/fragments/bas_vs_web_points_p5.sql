-- GENERATED COPY of sql/analytics/fragments/bas_vs_web_points_p5.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
carried AS (
  SELECT equipment_id, t, src, bas,
         MAX(web) OVER (PARTITION BY equipment_id, grp) AS web,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY equipment_id, grp) AS web_t
  FROM grouped
)
