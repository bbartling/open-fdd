web AS (
  SELECT p.equipment_id, p.max_age_ms, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.web_key = s.point_key
  WHERE s.site_id = {site_id}
)
