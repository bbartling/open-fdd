eligible AS (
  SELECT equipment_uri AS equipment_id, assessment_status, reason_code
  FROM fdd.rdf_validation_status
  WHERE site_id = {site_id} AND computation_id = {computation_id}
    AND assessment_status = 'ELIGIBLE' AND conforms = TRUE
)
