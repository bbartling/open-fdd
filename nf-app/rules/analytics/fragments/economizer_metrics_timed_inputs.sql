-- GENERATED COPY of sql/analytics/fragments/economizer_metrics_timed_inputs.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
roles AS (
{roles}
),
src AS (
  SELECT r.equipment_id, r.role, s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN roles r ON r.point_key = s.point_key
  WHERE s.site_id = {site_id}
),
win AS (
  SELECT equipment_id, role, point_key, t, value FROM src WHERE 1 = 1{window_filter}
),
damper_scale AS (
  SELECT point_key, CASE WHEN MAX(value) > 1.0 THEN 100.0 ELSE 1.0 END AS div
  FROM win
  WHERE role = 'damper_position'
  GROUP BY point_key
),
grid AS (
  SELECT w.equipment_id, w.t,
         MAX(CASE WHEN w.role = 'fan'
                  THEN CASE WHEN (CASE WHEN w.value > 1.5 THEN w.value / 100.0 ELSE w.value END) > 0.05 THEN 1 ELSE 0 END
                  ELSE 0 END) AS fan_on,
         MAX(CASE WHEN w.role = 'oat' THEN w.value END) AS oat,
         MAX(CASE WHEN w.role = 'return_air_temperature' THEN w.value END) AS return_air_temperature,
         MAX(CASE WHEN w.role = 'mixed_air_temperature' THEN w.value END) AS mixed_air_temperature,
         MAX(CASE WHEN w.role = 'damper_position' THEN w.value / d.div END) AS damper
  FROM win w
  LEFT JOIN damper_scale d ON d.point_key = w.point_key
  GROUP BY w.equipment_id, w.t
),
timed AS (
  SELECT equipment_id, t, fan_on, oat, return_air_temperature, mixed_air_temperature, damper,
         LEAD(t) OVER (PARTITION BY equipment_id ORDER BY t) - t AS dt_ms
  FROM grid
)
