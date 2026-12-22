design AS (
  SELECT eq.equipment_id, dp.param_name, dp.value_si, dp.value_text, dp.provenance, dp.target_si_unit
  FROM fdd.rdf_design_params dp
  INNER JOIN equip eq ON eq.equipment_uri = dp.equipment_uri
  WHERE dp.site_id = {site_id}
)
