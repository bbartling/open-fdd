-- GENERATED COPY of sql/analytics/anomaly_zscore.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Rolling z-score anomaly flags per point (trailing window, sample stddev).
-- Placeholders become checked literals at render; portable SQL over fdd.input_sample.
WITH {{> anomaly_zscore_trailing_window_scored }},
flagged AS (
  SELECT point_key, equipment_id, role, ts, value, dev, var,
         CASE WHEN var > 0 THEN dev * dev / var END AS z2,
         CASE WHEN var > 0 AND dev * dev > {threshold} * {threshold} * var THEN 1 ELSE 0 END AS is_anomaly
  FROM scored
),
events AS (
  SELECT point_key, equipment_id, role, ts, value, z2, is_anomaly,
         CASE WHEN is_anomaly = 1
               AND COALESCE(LAG(is_anomaly) OVER (PARTITION BY point_key ORDER BY ts), 0) = 0
              THEN 1 ELSE 0 END AS is_event
  FROM flagged
)
SELECT point_key, equipment_id, role, ts, value, z2, is_anomaly, is_event
FROM events{flag_filter}
ORDER BY point_key, ts
