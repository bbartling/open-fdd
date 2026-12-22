validation AS (
  SELECT eq.equipment_id, v.assessment_status, v.reason_code, v.conforms
  FROM fdd.rdf_validation_status v
  INNER JOIN equip eq ON eq.equipment_uri = v.equipment_uri
  WHERE v.site_id = {site_id} AND v.computation_id = {computation_id} AND v.subject_id = {subject_id}
)
