-- Equipment-level coil valve / temperature-pair availability ({{> coil_perf_pairs}}).
pairs AS (
  SELECT equipment_id,
    CASE WHEN COUNT(htg) + COUNT(clg) = 0 OR COUNT(heat_rise) + COUNT(cool_drop) = 0 THEN 1 ELSE 0 END AS no_pair,
    CASE WHEN COUNT(htg) + COUNT(clg) = 0 THEN 'no_coil_valve'
         WHEN COUNT(heat_rise) + COUNT(cool_drop) = 0 THEN 'no_temperature_pair'
         ELSE 'assessed' END AS assessment
  FROM h
  GROUP BY equipment_id
)
