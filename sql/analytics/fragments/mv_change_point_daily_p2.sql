daily AS (
  SELECT point_key, equipment_id, role, day_ms, AVG(value) AS avg_val, COUNT(*) AS n
  FROM win
  GROUP BY point_key, equipment_id, role, day_ms
  HAVING COUNT(*) >= 6
)
