-- GENERATED COPY of sql/analytics/motor_weekly_runtime.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
WITH {{> mwr_src_chosen_series}},
{{> mwr_week_occ_slots}},
counted AS (
  SELECT x.equipment_id, x.role, x.family, x.t,
         CASE WHEN EXISTS (SELECT 1 FROM weeks w WHERE w.equipment_id = x.equipment_id)
              THEN (SELECT MAX(w.week_ms) FROM weeks w WHERE w.equipment_id = x.equipment_id AND w.week_ms <= x.t)
              ELSE x.t - ((x.t - 345600000) % 604800000) END AS week_ms,
         CASE WHEN EXISTS (SELECT 1 FROM occ o
                            WHERE o.equipment_id = x.equipment_id AND o.start_ms <= x.t AND x.t < o.end_ms)
              THEN 1 ELSE 0 END AS occ_flag,
         CASE WHEN (CASE WHEN x.value > 1.5 THEN x.value / 100.0 ELSE x.value END) > 0.05
                   AND x.dt_ms > 0 AND x.dt_ms <= {max_gap_ms}
              THEN x.dt_ms ELSE 0 END AS on_ms
  FROM series x
),
{{> mwr_oat_weekly_tail}}
SELECT equipment_id, signal, motor_family, week_start_ms, run_hours, n_samples, partial_week, avg_oat_c, in_hours
FROM capped
WHERE week_start_ms > last_week_ms - {cap_ms}
ORDER BY equipment_id, motor_family, week_start_ms
