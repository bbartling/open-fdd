-- Pilot: cooling on-hours intensity vs RDF rated_cooling_capacity (kW).
WITH {{> rdf_equipment_registry }},
{{> rdf_design_param_pivot }},
src AS (
  SELECT p.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id} AND p.role = {proof_role}{window_filter}
),
step AS (
  SELECT equipment_id, t, CASE WHEN (CASE WHEN value > 1.5 THEN value / 100.0 ELSE value END) > 0.05 THEN 1 ELSE 0 END AS on_flag,
         LEAD(t) OVER (PARTITION BY equipment_id ORDER BY t) - t AS dt_ms FROM src
),
on_h AS (
  SELECT equipment_id, SUM(CASE WHEN on_flag = 1 AND dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END) / 3.6e6 AS cooling_on_h
  FROM step GROUP BY equipment_id
)
SELECT o.equipment_id, o.cooling_on_h, d.value_si AS rated_cooling_capacity_kw,
       CASE WHEN d.value_si > 0 THEN o.cooling_on_h / d.value_si END AS cooling_on_h_per_kw_rated
FROM on_h o LEFT JOIN design d ON d.equipment_id = o.equipment_id AND d.param_name = 'rated_cooling_capacity'
ORDER BY o.equipment_id
