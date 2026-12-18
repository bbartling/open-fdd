-- GENERATED COPY of sql/analytics/fragments/reset_scatter_p5.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
carried AS (
  SELECT scatter_id, t, src, y,
         MAX(x) OVER (PARTITION BY scatter_id, grp) AS x,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY scatter_id, grp) AS x_t
  FROM grouped
)
