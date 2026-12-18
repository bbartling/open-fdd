win AS (
  SELECT point_key, equipment_id, role, value,
         ((t % 86400000) + 86400000) % 86400000 AS ms_of_day
  FROM src WHERE 1 = 1{window_filter}
)
