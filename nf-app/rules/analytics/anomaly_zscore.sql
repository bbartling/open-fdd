-- GENERATED COPY of sql/analytics/anomaly_zscore.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Rolling z-score anomaly flags per point (trailing window, sample stddev).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> anomaly_zscore_p0 }},
{{> anomaly_zscore_p1 }},
{{> anomaly_zscore_p2 }},
{{> anomaly_zscore_p3 }},
{{> anomaly_zscore_p4 }},
{{> anomaly_zscore_p5 }}
SELECT point_key, equipment_id, role, ts, value, z2, is_anomaly, is_event
FROM events{flag_filter}
ORDER BY point_key, ts
