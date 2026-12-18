grouped AS (
  SELECT equipment_id, t, src, bas, web,
         COUNT(web) OVER (PARTITION BY equipment_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
)
