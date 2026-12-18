capped AS (
  SELECT equipment_id, role, point_key, t, value, dist,
         ROW_NUMBER() OVER (PARTITION BY equipment_id, role, point_key ORDER BY dist DESC, t, value) AS k
  FROM dist
)
