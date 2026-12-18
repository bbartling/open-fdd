-- GENERATED COPY of sql/analytics/meter_daily.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Daily meter aggregates per point (UTC day buckets).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- delta_val is max minus min per UTC day bucket (portable ms modulo).
WITH {{> meter_daily_plumbing }}
SELECT point_key, equipment_id, role, day_ms, COUNT(*) AS n, MIN(value) AS min_val, MAX(value) AS max_val,
       AVG(value) AS avg_val, MAX(value) - MIN(value) AS delta_val
FROM win
GROUP BY point_key, equipment_id, role, day_ms
ORDER BY day_ms DESC, point_key
LIMIT {limit}
