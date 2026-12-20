-- Pilot: economizer fan-hours with RDF design OA fraction and capability context.
WITH {{> pilot_economizer_timed_inputs }},
{{> rdf_equipment_registry }},
{{> rdf_design_param_pivot }},
{{> rdf_validation_for_computation }},
fan AS (
  SELECT equipment_id, SUM(CASE WHEN fan_on = 1 AND dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END) / 3.6e6 AS fan_on_h
  FROM timed GROUP BY equipment_id
),
ctx AS (
  SELECT f.equipment_id, f.fan_on_h,
         MAX(CASE WHEN d.param_name = 'design_supply_airflow' THEN d.value_si END) AS design_supply_airflow_lps,
         MAX(CASE WHEN d.param_name = 'min_oa_fraction' THEN d.value_si END) AS min_oa_fraction,
         MAX(CASE WHEN d.param_name = 'economizer_type' THEN d.value_text END) AS economizer_type
  FROM fan f LEFT JOIN design d ON d.equipment_id = f.equipment_id GROUP BY f.equipment_id, f.fan_on_h
)
SELECT c.equipment_id, c.fan_on_h, c.design_supply_airflow_lps, c.min_oa_fraction, c.economizer_type,
       COALESCE(v.assessment_status, 'NOT_ASSESSED') AS assessment_status, v.reason_code
FROM ctx c LEFT JOIN validation v ON v.equipment_id = c.equipment_id ORDER BY c.equipment_id
