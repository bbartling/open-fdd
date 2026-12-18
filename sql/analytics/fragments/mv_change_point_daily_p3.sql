ranked AS (
  SELECT point_key, equipment_id, role, day_ms, avg_val, n,
         LAG(avg_val) OVER (PARTITION BY point_key ORDER BY day_ms) AS prev_avg
  FROM daily
)
