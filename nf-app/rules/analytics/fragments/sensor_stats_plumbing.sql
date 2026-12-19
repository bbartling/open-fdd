-- GENERATED COPY of sql/analytics/fragments/sensor_stats_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
src AS (
  SELECT s.point_key, p.equipment_id, p.role, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
  WHERE s.site_id = {site_id}{point_filter}
),
win AS (
  SELECT point_key, equipment_id, role, t, value FROM src WHERE 1 = 1{window_filter}
),
mean AS (
  SELECT point_key, AVG(value) AS avg_val FROM win GROUP BY point_key
)
