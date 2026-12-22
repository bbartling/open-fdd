-- Pilot: sum submeter daily deltas onto served equipment via fdd.rdf_topology_edges (meters).
WITH {{> rdf_equipment_registry }},
{{> pilot_meter_daily_buckets }},
{{> topology_meter_edges }},
rollup AS (
  SELECT e.served_equipment_id AS equipment_id, d.day_ms, SUM(d.delta_val) AS served_energy_delta
  FROM meter_edges e
  INNER JOIN daily d ON d.equipment_id = e.meter_id AND d.role = 'electric_energy'
  WHERE e.medium = 'electric'
  GROUP BY e.served_equipment_id, d.day_ms
)
SELECT equipment_id, day_ms, served_energy_delta
FROM rollup
WHERE served_energy_delta IS NOT NULL
ORDER BY equipment_id, day_ms DESC
LIMIT {limit}
