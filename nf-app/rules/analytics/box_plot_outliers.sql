-- GENERATED COPY of sql/analytics/box_plot_outliers.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Box-plot outliers beyond Tukey fences (same fan filter as box_plot_stats).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> box_plot_outliers_p0 }},
{{> box_plot_outliers_p1 }},
{{> box_plot_outliers_p2 }},
{{> box_plot_outliers_p3 }}
SELECT {site_id} AS site_id, equipment_id, role, point_key, t AS ts_ms, value
FROM capped
WHERE k <= {per_series}
ORDER BY dist DESC, t, equipment_id, role, point_key
LIMIT {total}
