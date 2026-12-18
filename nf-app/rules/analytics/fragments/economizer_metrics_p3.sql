-- GENERATED COPY of sql/analytics/fragments/economizer_metrics_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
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
)
