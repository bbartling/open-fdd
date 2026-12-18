win AS (
  SELECT point_key, equipment_id, role, t, value FROM src WHERE 1 = 1{window_filter}
),
mean AS (
  SELECT point_key, AVG(value) AS avg_val FROM win GROUP BY point_key
)
