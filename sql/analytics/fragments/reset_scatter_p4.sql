grouped AS (
  SELECT scatter_id, t, src, y, x,
         COUNT(x) OVER (PARTITION BY scatter_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
)
