-- GENERATED COPY of sql/analytics/zone_comfort.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Occupied-sample comfort band share per zone temperature point.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- Occupied intervals are half-open on epoch ms; overlapping slots count once.
WITH {{> zone_comfort_p0 }},
{{> zone_comfort_p1 }},
{{> zone_comfort_p2 }},
{{> zone_comfort_p3 }}
SELECT point_key, equipment_id, role, n_occ, n_in_band, 100.0 * n_in_band / n_occ AS pct_in_band
FROM agg
ORDER BY pct_in_band, point_key
