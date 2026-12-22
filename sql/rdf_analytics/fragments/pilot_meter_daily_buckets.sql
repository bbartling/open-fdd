src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  INNER JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id} AND p.role = 'electric_energy'{point_filter}
),
win AS (
  SELECT point_key, equipment_id, role, value, t - (((t % 86400000) + 86400000) % 86400000) AS day_ms
  FROM src WHERE 1 = 1{window_filter}
),
daily AS (
  SELECT point_key, equipment_id, role, day_ms, MAX(value) - MIN(value) AS delta_val
  FROM win GROUP BY point_key, equipment_id, role, day_ms
)
