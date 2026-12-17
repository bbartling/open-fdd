-- GENERATED COPY of sql/analytics/fragments/mwr_aligned_intervals.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
aligned AS (
  SELECT x.equipment_id, x.role, x.family, x.t, x.dt_ms, x.value,
         CASE WHEN EXISTS (SELECT 1 FROM weeks w WHERE w.equipment_id = x.equipment_id)
              THEN (SELECT MAX(w.week_ms) FROM weeks w WHERE w.equipment_id = x.equipment_id AND w.week_ms <= x.t)
              ELSE x.t - ((x.t - 345600000) % 604800000) END AS week_ms,
         CASE WHEN EXISTS (SELECT 1 FROM occ o
                            WHERE o.equipment_id = x.equipment_id AND o.start_ms <= x.t AND x.t < o.end_ms)
              THEN 1 ELSE 0 END AS occ_flag
  FROM series x
)
