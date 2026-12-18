-- GENERATED COPY of sql/analytics/fragments/box_plot_outliers_p3.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
capped AS (
  SELECT equipment_id, role, point_key, t, value, dist,
         ROW_NUMBER() OVER (PARTITION BY equipment_id, role, point_key ORDER BY dist DESC, t, value) AS k
  FROM dist
)
