-- GENERATED COPY of sql/analytics/fragments/reset_scatter_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
pairs AS (
{pairs}
),
ys AS (
  SELECT p.scatter_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.y_key = s.point_key
  WHERE s.site_id = {site_id}
),
xs AS (
  SELECT p.scatter_id, p.max_age_ms, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.x_key = s.point_key
  WHERE s.site_id = {site_id}
),
stream AS (
  SELECT scatter_id, t, 2 AS src, value AS y, CAST(NULL AS DOUBLE PRECISION) AS x
  FROM ys
  WHERE 1 = 1{window_filter}
  UNION ALL
  SELECT w.scatter_id, w.t, 1, NULL, w.value
  FROM xs w
  WHERE 1 = 1{x_window_filter}
),
grouped AS (
  SELECT scatter_id, t, src, y, x,
         COUNT(x) OVER (PARTITION BY scatter_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
),
carried AS (
  SELECT scatter_id, t, src, y,
         MAX(x) OVER (PARTITION BY scatter_id, grp) AS x,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY scatter_id, grp) AS x_t
  FROM grouped
)
