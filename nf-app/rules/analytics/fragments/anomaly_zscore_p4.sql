-- GENERATED COPY of sql/analytics/fragments/anomaly_zscore_p4.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
flagged AS (
  SELECT point_key, equipment_id, role, ts, value, dev, var,
         CASE WHEN var > 0 THEN dev * dev / var END AS z2,
         CASE WHEN var > 0 AND dev * dev > {threshold} * {threshold} * var THEN 1 ELSE 0 END AS is_anomaly
  FROM scored
)
