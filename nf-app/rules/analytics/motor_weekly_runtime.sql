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
{{> mwr_oat_carry}},
weekly AS (
SELECT equipment_id,
       role AS signal,
       family AS motor_family,
       week_ms AS week_start_ms,
       SUM(on_ms) / 3600000.0 AS run_hours,
       COUNT(*) AS n_samples,
       CASE WHEN MAX(t) - MIN(t) < 518400000 THEN 1 ELSE 0 END AS partial_week,
       AVG(CASE WHEN on_ms > 0 AND oat IS NOT NULL AND t - oat_t <= {max_gap_ms} THEN oat END) AS avg_oat_c,
       CASE WHEN {use_occ} = 1 THEN SUM(CASE WHEN occ_flag = 1 THEN on_ms ELSE 0 END) / 3600000.0 END AS in_hours
FROM carried
WHERE src = 2
GROUP BY equipment_id, role, family, week_ms
HAVING SUM(on_ms) > 0
),
capped AS (
  SELECT w.*, MAX(week_start_ms) OVER (PARTITION BY equipment_id, motor_family) AS last_week_ms
  FROM weekly w
)
SELECT equipment_id, signal, motor_family, week_start_ms, run_hours, n_samples, partial_week, avg_oat_c, in_hours
FROM capped
WHERE week_start_ms > last_week_ms - {cap_ms}
ORDER BY equipment_id, motor_family, week_start_ms
