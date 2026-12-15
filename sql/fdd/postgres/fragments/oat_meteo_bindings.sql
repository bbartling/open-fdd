-- OAT-METEO (#1949): site-wide input_point bindings and per-equipment subject point_id.
oat_role AS (
  SELECT equipment_id, point_id
  FROM input_point
  WHERE role = 'outdoor_air_intake_temperature'
),
equip_point AS (
  SELECT equipment_id, point_id FROM oat_role
  UNION
  SELECT h.equipment_id, COALESCE(b.point_id, h.equipment_id) AS point_id
  FROM history h
  LEFT JOIN oat_role b USING (equipment_id)
),
share AS (
  SELECT point_id, CAST(COUNT(DISTINCT equipment_id) AS INT) AS n_equip
  FROM oat_role
  GROUP BY point_id
)
