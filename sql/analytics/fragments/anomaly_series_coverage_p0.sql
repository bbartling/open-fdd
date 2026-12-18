pts AS (
  SELECT p.point_key, p.equipment_id, p.role
  FROM fdd.point p
  WHERE p.site_id = {site_id}{point_filter_p}{role_filter}
)
