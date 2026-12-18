carried AS (
  SELECT equipment_id, t, src, bas,
         MAX(web) OVER (PARTITION BY equipment_id, grp) AS web,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY equipment_id, grp) AS web_t
  FROM grouped
)
