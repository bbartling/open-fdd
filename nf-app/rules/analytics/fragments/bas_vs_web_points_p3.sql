-- GENERATED COPY of sql/analytics/fragments/bas_vs_web_points_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
stream AS (
  SELECT equipment_id, t, 2 AS src, value AS bas, CAST(NULL AS DOUBLE PRECISION) AS web
  FROM bas
  WHERE 1 = 1{window_filter}
  UNION ALL
  SELECT w.equipment_id, w.t, 1, NULL, w.value
  FROM web w
  WHERE 1 = 1{web_window_filter}
)
