-- GENERATED COPY of sql/analytics/economizer_metrics.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Economizer free-cooling metrics per air handler (fan-on grid).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Fan-on grid and eligibility inputs live in economizer_metrics_timed_inputs.
WITH {{> economizer_metrics_timed_inputs }},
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
{{> economizer_residual_aggregates }}
SELECT tt.equipment_id, tt.fan_on_ms, tt.n_fan_on, tt.n_identifiable, tt.n_resid, m.median_resid, tt.mae_resid
FROM totals tt
LEFT JOIN med m ON m.equipment_id = tt.equipment_id
WHERE tt.n_fan_on > 0
ORDER BY tt.equipment_id
