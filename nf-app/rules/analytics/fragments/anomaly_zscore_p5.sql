-- GENERATED COPY of sql/analytics/fragments/anomaly_zscore_p5.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
events AS (
  SELECT point_key, equipment_id, role, ts, value, z2, is_anomaly,
         CASE WHEN is_anomaly = 1
               AND COALESCE(LAG(is_anomaly) OVER (PARTITION BY point_key ORDER BY ts), 0) = 0
              THEN 1 ELSE 0 END AS is_event
  FROM flagged
)
