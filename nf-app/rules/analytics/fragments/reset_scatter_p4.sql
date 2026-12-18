-- GENERATED COPY of sql/analytics/fragments/reset_scatter_p4.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
grouped AS (
  SELECT scatter_id, t, src, y, x,
         COUNT(x) OVER (PARTITION BY scatter_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
)
