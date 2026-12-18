-- GENERATED COPY of sql/analytics/fragments/bas_vs_web_points_p4.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
grouped AS (
  SELECT equipment_id, t, src, bas, web,
         COUNT(web) OVER (PARTITION BY equipment_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
)
