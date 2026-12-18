-- FILTER-LOAD equipment path selection ({{> filter_load_avail}}).
avail AS (
  SELECT equipment_id,
    CASE WHEN COUNT(filter_air_pressure_delta) > 0 THEN 'filter_dp'
         WHEN COUNT(supply_fan_electric_power) > 0 AND COUNT(discharge_air_volume_flow_rate) > 0 THEN 'fan_effort'
         ELSE 'no_filter_inputs' END AS path
  FROM started
  GROUP BY equipment_id
)
