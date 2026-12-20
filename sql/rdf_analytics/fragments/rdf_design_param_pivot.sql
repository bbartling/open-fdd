design AS (
  SELECT equipment_uri AS equipment_id, param_name,
         value_si, value_text, provenance, target_si_unit
  FROM fdd.rdf_design_params
  WHERE site_id = {site_id}
)
