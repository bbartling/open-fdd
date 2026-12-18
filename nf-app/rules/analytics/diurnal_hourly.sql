-- GENERATED COPY of sql/analytics/diurnal_hourly.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Mean by UTC hour of day per point over the window.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- UTC hour uses integer ms-of-day arithmetic (portable across engines).
WITH {{> diurnal_hourly_p0 }},
{{> diurnal_hourly_p1 }},
{{> diurnal_hourly_p2 }}
SELECT point_key, equipment_id, role, hour_utc, AVG(value) AS avg_val, COUNT(*) AS n
FROM hourly
GROUP BY point_key, equipment_id, role, hour_utc
ORDER BY point_key, hour_utc
