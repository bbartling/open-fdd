-- GENERATED COPY of sql/analytics/fragments/pid_hunting_proxy_p2.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
stats AS (
  SELECT w.point_key, w.equipment_id, w.role, MAX(m.n) AS n, MAX(m.avg_val) AS avg_val,
         CASE WHEN MAX(m.min_val) = MAX(m.max_val) THEN 0.0
              ELSE SUM((w.value - m.avg_val) * (w.value - m.avg_val)) / (MAX(m.n) - 1) END AS var_val
  FROM win w JOIN mean m ON m.point_key = w.point_key
  WHERE m.n >= 12
  GROUP BY w.point_key, w.equipment_id, w.role
)
