meter_edges AS (
  SELECT upstream_uri AS meter_uri, downstream_uri AS equipment_uri, medium
  FROM fdd.rdf_topology_edges
  WHERE site_id = {site_id} AND relation = 'meters'
)
