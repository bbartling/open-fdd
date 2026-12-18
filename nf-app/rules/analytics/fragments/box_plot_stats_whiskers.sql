-- GENERATED COPY of sql/analytics/fragments/box_plot_stats_whiskers.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
wh AS (
  SELECT f.equipment_id, f.role, f.point_key,
         MIN(CASE WHEN r.value >= f.lo_f THEN r.value END) AS whisker_lo,
         MAX(CASE WHEN r.value <= f.hi_f THEN r.value END) AS whisker_hi,
         SUM(CASE WHEN r.value < f.lo_f OR r.value > f.hi_f THEN 1 ELSE 0 END) AS n_outliers
  FROM fence f
  JOIN ranked r ON r.equipment_id = f.equipment_id AND r.role = f.role AND r.point_key = f.point_key
  GROUP BY f.equipment_id, f.role, f.point_key
),
used AS (
  SELECT equipment_id, role, point_key, COUNT(*) AS n
  FROM ranked
  GROUP BY equipment_id, role, point_key
)
