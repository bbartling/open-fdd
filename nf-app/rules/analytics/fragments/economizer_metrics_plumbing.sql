-- GENERATED COPY of sql/analytics/fragments/economizer_metrics_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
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
),
scored AS (
  SELECT equipment_id, t, fan_on,
         CASE WHEN fan_on = 1 AND dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END AS on_ms,
         CASE WHEN fan_on = 1 AND oat IS NOT NULL AND return_air_temperature IS NOT NULL
                   AND ABS(oat - return_air_temperature) >= {dt_min} THEN 1 ELSE 0 END AS ident,
         CASE WHEN fan_on = 1 AND oat IS NOT NULL AND return_air_temperature IS NOT NULL AND mixed_air_temperature IS NOT NULL
                   AND ABS(oat - return_air_temperature) >= {dt_min} AND damper IS NOT NULL
              THEN mixed_air_temperature - (return_air_temperature + damper * (oat - return_air_temperature)) END AS resid
  FROM timed
),
ranked AS (
  SELECT equipment_id, resid,
         ROW_NUMBER() OVER (PARTITION BY equipment_id ORDER BY resid, t) AS rn,
         COUNT(*) OVER (PARTITION BY equipment_id) AS n
  FROM scored
  WHERE resid IS NOT NULL
),
med AS (
  SELECT equipment_id, AVG(resid) AS median_resid
  FROM ranked
  WHERE 2 * rn IN (n, n + 1, n + 2)
  GROUP BY equipment_id
),
totals AS (
  SELECT equipment_id,
         SUM(on_ms) AS fan_on_ms,
         SUM(fan_on) AS n_fan_on,
         SUM(ident) AS n_identifiable,
         COUNT(resid) AS n_resid,
         AVG(ABS(resid)) AS mae_resid
  FROM scored
  GROUP BY equipment_id
)
