equip AS (
  SELECT equipment_id, equipment_uri
  FROM fdd.rdf_equipment
  WHERE site_id = {site_id}
)
