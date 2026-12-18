xs AS (
  SELECT p.scatter_id, p.max_age_ms, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.x_key = s.point_key
  WHERE s.site_id = {site_id}
)
