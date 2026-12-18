-- GENERATED COPY of sql/analytics/fragments/anomaly_series_coverage_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
pts AS (
  SELECT p.point_key, p.equipment_id, p.role
  FROM fdd.point p
  WHERE p.site_id = {site_id}{point_filter_p}{role_filter}
),
src AS (
  SELECT s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pts ON pts.point_key = s.point_key
  WHERE s.site_id = {site_id}
),
win AS (
  SELECT point_key, value FROM src WHERE 1 = 1{window_filter}
),
agg AS (
  SELECT point_key, COUNT(*) AS n, AVG(value) AS avg_val, MIN(value) AS min_val, MAX(value) AS max_val
  FROM win GROUP BY point_key
),
spread AS (
  SELECT w.point_key, CASE WHEN a.min_val = a.max_val THEN 0.0
                           ELSE SUM((w.value - a.avg_val) * (w.value - a.avg_val)) END AS ss
  FROM win w JOIN agg a ON a.point_key = w.point_key
  GROUP BY w.point_key, a.min_val, a.max_val
)
