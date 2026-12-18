src AS (
  SELECT s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pts ON pts.point_key = s.point_key
  WHERE s.site_id = {site_id}
)
