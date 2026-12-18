-- GENERATED COPY of sql/analytics/anomaly_series_coverage.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Z-score screen: per-point coverage, variance and short/constant flags.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> anomaly_series_coverage_p0 }},
{{> anomaly_series_coverage_p1 }},
{{> anomaly_series_coverage_p2 }},
{{> anomaly_series_coverage_p3 }}
SELECT pts.point_key, pts.equipment_id, pts.role,
       COALESCE(a.n, 0) AS n,
       CASE WHEN a.n > 1 THEN sp.ss / (a.n - 1) END AS var_val,
       CASE WHEN COALESCE(a.n, 0) < {window} THEN 1 ELSE 0 END AS is_short,
       CASE WHEN a.n > 1 AND a.min_val = a.max_val THEN 1 ELSE 0 END AS is_constant
FROM pts
LEFT JOIN agg a ON a.point_key = pts.point_key
LEFT JOIN spread sp ON sp.point_key = pts.point_key
ORDER BY pts.point_key
