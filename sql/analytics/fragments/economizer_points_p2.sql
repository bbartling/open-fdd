win AS (
  SELECT equipment_id, role, point_key, t, value FROM src WHERE 1 = 1{window_filter}
)
