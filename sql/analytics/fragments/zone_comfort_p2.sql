occ AS (
  SELECT point_key, equipment_id, role, value
  FROM src
  WHERE EXISTS (SELECT 1 FROM occupied o WHERE src.t >= o.start_ms AND src.t < o.end_ms){window_filter}
)
