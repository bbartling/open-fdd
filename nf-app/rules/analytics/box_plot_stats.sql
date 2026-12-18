-- GENERATED COPY of sql/analytics/box_plot_stats.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Box-plot statistics per series with optional fan-running filter.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> box_plot_stats_plumbing }},
fence AS (
  SELECT equipment_id, role, point_key, n, mn, mx, mean, p25, med, p75, p75 - p25 AS iqr,
         p25 - 1.5 * (p75 - p25) AS lo_f, p75 + 1.5 * (p75 - p25) AS hi_f
  FROM pc
),
{{> box_plot_stats_whiskers }}
SELECT {site_id} AS site_id, t.equipment_id, t.role, t.point_key, COALESCE(u.n, 0) AS n, t.n_total,
       f.mn AS min, f.p25, f.med AS median, f.p75, f.mx AS max, f.mean, f.iqr,
       w.whisker_lo, w.whisker_hi, w.n_outliers, t.filter_status, t.n_filtered_out
FROM tot t
LEFT JOIN used u ON u.equipment_id = t.equipment_id AND u.role = t.role AND u.point_key = t.point_key
LEFT JOIN fence f ON f.equipment_id = t.equipment_id AND f.role = t.role AND f.point_key = t.point_key
LEFT JOIN wh w ON w.equipment_id = t.equipment_id AND w.role = t.role AND w.point_key = t.point_key
ORDER BY t.equipment_id, t.role, t.point_key
