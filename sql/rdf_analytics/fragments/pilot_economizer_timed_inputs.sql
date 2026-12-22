roles AS (
{roles}
),
fan_src AS (
  SELECT r.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  INNER JOIN roles r ON r.point_key = s.point_key AND r.role = 'fan'
  WHERE s.site_id = {site_id}
),
fan_grid AS (
  SELECT equipment_id, t,
    CASE WHEN (CASE WHEN value > 1.5 THEN value / 100.0 ELSE value END) > 0.05 THEN 1 ELSE 0 END AS fan_on
  FROM fan_src WHERE 1 = 1{window_filter}
),
timed AS (
  SELECT equipment_id, t, fan_on,
    LEAD(t) OVER (PARTITION BY equipment_id ORDER BY t) - t AS dt_ms
  FROM fan_grid
)
