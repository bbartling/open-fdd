src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}
    AND p.equipment_id IS NOT NULL
    AND p.role IN ({motor_roles}){equipment_filter}
)
