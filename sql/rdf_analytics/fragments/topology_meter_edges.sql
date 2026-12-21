meter_edges AS (
  SELECT DISTINCT mu.equipment_id AS meter_id, de.equipment_id AS served_equipment_id, t.medium
  FROM fdd.rdf_topology_edges t
  INNER JOIN equip mu ON mu.equipment_uri = t.upstream_uri
  INNER JOIN equip de ON de.equipment_uri = t.downstream_uri
  WHERE t.site_id = {site_id} AND t.relation = 'meters'
)
