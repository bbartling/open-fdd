-- Pilot: motor run hours per RDF-rated electrical power (kW).
WITH {{> rdf_equipment_registry }},
{{> rdf_design_param_pivot }},
src AS (
  SELECT p.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id} AND p.role = {motor_role}{window_filter}
),
step AS (
  SELECT equipment_id, t, value, LEAD(t) OVER (PARTITION BY equipment_id ORDER BY t) - t AS dt_ms FROM src
),
hrs AS (
  SELECT equipment_id, SUM(CASE WHEN (CASE WHEN value > 1.5 THEN value / 100.0 ELSE value END) > 0.05
         AND dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END) / 3.6e6 AS run_hours
  FROM step GROUP BY equipment_id
)
SELECT h.equipment_id, h.run_hours, d.value_si AS motor_rated_power_kw,
       CASE WHEN d.value_si > 0 THEN h.run_hours / d.value_si END AS run_hours_per_kw
FROM hrs h LEFT JOIN design d ON d.equipment_id = h.equipment_id AND d.param_name = 'motor_rated_power'
ORDER BY h.equipment_id
