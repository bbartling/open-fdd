windowed AS (
  SELECT point_key, equipment_id, role
  FROM src
  WHERE 1 = 1{window_filter}
)
