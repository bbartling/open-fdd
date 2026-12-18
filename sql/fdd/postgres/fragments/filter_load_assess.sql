-- FILTER-LOAD assessment label per equipment ({{> filter_load_assess}}).
assess AS (
  SELECT av.equipment_id,
    CASE WHEN av.path = 'no_filter_inputs' THEN 'no_filter_inputs'
         WHEN av.path = 'fan_effort' AND COALESCE(bh.hours, 0.0) < 4.0 THEN 'insufficient_baseline'
         ELSE 'assessed' END AS assessment,
    av.path
  FROM avail av
  LEFT JOIN baseline_hours bh ON bh.equipment_id = av.equipment_id
)
