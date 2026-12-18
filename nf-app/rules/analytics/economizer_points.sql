-- GENERATED COPY of sql/analytics/economizer_points.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Economizer fan-on grid points with MAT residual and OA fraction.
WITH {{> economizer_points_p0 }},
{{> economizer_points_p1 }},
{{> economizer_points_p2 }},
{{> economizer_points_p3 }}
SELECT equipment_id, t,
       oat, return_air_temperature, mixed_air_temperature,
       oat - return_air_temperature AS d_or,
       mixed_air_temperature - return_air_temperature AS d_mr,
       CASE WHEN ABS(oat - return_air_temperature) >= {dt_min} THEN 1 ELSE 0 END AS identifiable,
       damper * 100.0 AS damper_position,
       CASE WHEN ABS(oat - return_air_temperature) >= {dt_min} AND mixed_air_temperature IS NOT NULL AND damper IS NOT NULL
            THEN mixed_air_temperature - (return_air_temperature + damper * (oat - return_air_temperature)) END AS mat_resid,
       CASE WHEN ABS(oat - return_air_temperature) >= {dt_min} AND mixed_air_temperature IS NOT NULL
            THEN CASE WHEN 100.0 * (mixed_air_temperature - return_air_temperature) / (oat - return_air_temperature) < -20.0 THEN -20.0
                      WHEN 100.0 * (mixed_air_temperature - return_air_temperature) / (oat - return_air_temperature) > 120.0 THEN 120.0
                      ELSE 100.0 * (mixed_air_temperature - return_air_temperature) / (oat - return_air_temperature) END END AS oa_frac_pct
FROM grid
WHERE fan_on = 1 AND oat IS NOT NULL AND return_air_temperature IS NOT NULL
ORDER BY equipment_id, t
