-- GENERATED COPY of sql/analytics/box_plot_outliers.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Box-plot outliers beyond Tukey fences (same fan filter as box_plot_stats).
WITH {{> box_plot_outliers_fan_ranked }},
{{> box_plot_tukey_fences }},
dist AS (
  SELECT r.equipment_id, r.role, r.point_key, r.t, r.value,
         CASE WHEN r.value < f.lo_f THEN f.lo_f - r.value ELSE r.value - f.hi_f END AS dist
  FROM fence f
  JOIN ranked r ON r.equipment_id = f.equipment_id AND r.role = f.role AND r.point_key = f.point_key
  WHERE r.value < f.lo_f OR r.value > f.hi_f
),
capped AS (
  SELECT equipment_id, role, point_key, t, value, dist,
         ROW_NUMBER() OVER (PARTITION BY equipment_id, role, point_key ORDER BY dist DESC, t, value) AS k
  FROM dist
)
SELECT {site_id} AS site_id, equipment_id, role, point_key, t AS ts_ms, value
FROM capped
WHERE k <= {per_series}
ORDER BY dist DESC, t, equipment_id, role, point_key
LIMIT {total}
