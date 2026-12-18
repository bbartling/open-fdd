-- GENERATED COPY of sql/analytics/zone_percentile_band.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Zone temperature percentile band per UTC time bucket.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- p10/p50/p90 use linear interpolation between order-stat neighbors when n >= min_zones.
WITH {{> zone_percentile_band_plumbing }}
SELECT t_ms, n,
       CASE WHEN n >= {min_zones} THEN a1 + fr1 * (COALESCE(b1, a1) - a1) END AS p10,
       CASE WHEN n >= {min_zones} THEN a5 + fr5 * (COALESCE(b5, a5) - a5) END AS p50,
       CASE WHEN n >= {min_zones} THEN a9 + fr9 * (COALESCE(b9, a9) - a9) END AS p90
FROM q
ORDER BY t_ms
