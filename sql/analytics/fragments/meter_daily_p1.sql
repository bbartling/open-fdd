win AS (
  SELECT point_key, equipment_id, role, value, t - (((t % 86400000) + 86400000) % 86400000) AS day_ms
  FROM src WHERE 1 = 1{window_filter}
)
