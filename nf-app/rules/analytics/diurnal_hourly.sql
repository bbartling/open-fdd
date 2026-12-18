-- GENERATED COPY of sql/analytics/diurnal_hourly.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Mean by UTC hour of day per point over the window.
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
-- UTC hour uses integer ms-of-day arithmetic (portable across engines).
-- AVG(value) is the visible hourly mean per point after window filter.
-- Hour buckets and window filter are in diurnal_hourly_plumbing.
WITH {{> diurnal_hourly_plumbing }}
SELECT point_key, equipment_id, role, hour_utc, AVG(value) AS avg_val, COUNT(*) AS n
FROM hourly
GROUP BY point_key, equipment_id, role, hour_utc
ORDER BY point_key, hour_utc
