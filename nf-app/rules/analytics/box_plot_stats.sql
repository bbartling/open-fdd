-- GENERATED COPY of sql/analytics/box_plot_stats.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Box-plot statistics per series with optional fan-running filter.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> box_plot_stats_p0 }},
{{> box_plot_stats_p1 }},
{{> box_plot_stats_p2 }},
{{> box_plot_stats_p3 }}
SELECT {site_id} AS site_id, t.equipment_id, t.role, t.point_key, COALESCE(u.n, 0) AS n, t.n_total,
       f.mn AS min, f.p25, f.med AS median, f.p75, f.mx AS max, f.mean, f.iqr,
       w.whisker_lo, w.whisker_hi, w.n_outliers, t.filter_status, t.n_filtered_out
FROM tot t
LEFT JOIN used u ON u.equipment_id = t.equipment_id AND u.role = t.role AND u.point_key = t.point_key
LEFT JOIN fence f ON f.equipment_id = t.equipment_id AND f.role = t.role AND f.point_key = t.point_key
LEFT JOIN wh w ON w.equipment_id = t.equipment_id AND w.role = t.role AND w.point_key = t.point_key
ORDER BY t.equipment_id, t.role, t.point_key
