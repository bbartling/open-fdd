-- GENERATED COPY of sql/analytics/fragments/anomaly_zscore_p1.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
centered AS (
  SELECT point_key, equipment_id, role, ts, value,
         value - AVG(value) OVER (PARTITION BY point_key) AS v
  FROM src
)
