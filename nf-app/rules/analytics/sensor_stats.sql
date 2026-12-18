-- GENERATED COPY of sql/analytics/sensor_stats.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Per-point sample statistics (variance, first/last ms) over the window.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> sensor_stats_p0 }},
{{> sensor_stats_p1 }}
SELECT w.point_key, w.equipment_id, w.role,
       COUNT(*) AS n,
       MIN(w.value) AS min_val,
       MAX(w.value) AS max_val,
       MAX(m.avg_val) AS avg_val,
       CASE WHEN COUNT(*) > 1
            THEN CASE WHEN MIN(w.value) = MAX(w.value) THEN 0.0
                      ELSE SUM((w.value - m.avg_val) * (w.value - m.avg_val)) / (COUNT(*) - 1) END END AS var_val,
       MIN(w.t) AS first_ms,
       MAX(w.t) AS last_ms
FROM win w
JOIN mean m ON m.point_key = w.point_key
GROUP BY w.point_key, w.equipment_id, w.role
ORDER BY w.point_key
