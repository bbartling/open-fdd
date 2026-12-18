tagged AS (
  SELECT DISTINCT equipment_id, role, point_key,
         {family_case} AS family,
         CASE WHEN role IN ({status_roles}) THEN 1 ELSE 2 END AS pref
  FROM windowed
)
