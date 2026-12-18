-- GENERATED COPY of sql/analytics/fragments/reset_scatter_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
stream AS (
  SELECT scatter_id, t, 2 AS src, value AS y, CAST(NULL AS DOUBLE PRECISION) AS x
  FROM ys
  WHERE 1 = 1{window_filter}
  UNION ALL
  SELECT w.scatter_id, w.t, 1, NULL, w.value
  FROM xs w
  WHERE 1 = 1{x_window_filter}
)
