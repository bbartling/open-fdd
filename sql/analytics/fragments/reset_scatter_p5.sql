carried AS (
  SELECT scatter_id, t, src, y,
         MAX(x) OVER (PARTITION BY scatter_id, grp) AS x,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY scatter_id, grp) AS x_t
  FROM grouped
)
