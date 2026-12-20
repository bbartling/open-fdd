roles AS (
{roles}
),
src AS (
  SELECT r.equipment_id, r.role, s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN roles r ON r.point_key = s.point_key
  WHERE s.site_id = {site_id}
),
win AS (SELECT equipment_id, role, t, value FROM src WHERE 1 = 1{window_filter}),
grid AS (
  SELECT w.equipment_id, w.t,
         MAX(CASE WHEN w.role = 'fan' AND (CASE WHEN w.value > 1.5 THEN w.value / 100.0 ELSE w.value END) > 0.05
              THEN 1 ELSE 0 END) AS fan_on,
         MAX(CASE WHEN w.role = 'oat' THEN w.value END) AS oat,
         MAX(CASE WHEN w.role = 'return_air_temperature' THEN w.value END) AS rat,
         MAX(CASE WHEN w.role = 'mixed_air_temperature' THEN w.value END) AS mat,
         MAX(CASE WHEN w.role = 'damper_position' THEN (CASE WHEN w.value > 1.0 THEN w.value / 100.0 ELSE w.value END) END) AS damper
  FROM win w GROUP BY w.equipment_id, w.t
),
timed AS (
  SELECT equipment_id, t, fan_on,
         LEAD(t) OVER (PARTITION BY equipment_id ORDER BY t) - t AS dt_ms
  FROM grid
)
