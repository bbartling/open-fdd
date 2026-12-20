-- GENERATED COPY of sql/analytics/motor_weekly_runtime.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Weekly motor run hours: normalized > 5%, valid dt_ms <= max_gap.
WITH {{> mwr_src_chosen_series}},
{{> mwr_week_occ_slots}},
{{> mwr_aligned_intervals}},
counted AS (
  SELECT equipment_id, role, family, t, week_ms, occ_flag,
         CAST(CASE WHEN (CASE WHEN value > 1.5 THEN value / 100.0 ELSE value END) > 0.05
              AND dt_ms > 0 AND dt_ms <= {max_gap_ms} THEN dt_ms ELSE 0 END AS BIGINT) AS on_ms
  FROM aligned
),
{{> mwr_oat_carry}},
weekly AS (
SELECT equipment_id, role AS signal, family AS motor_family, week_ms AS week_start_ms,
       SUM(on_ms) / 3600000.0 AS run_hours,
{{> mwr_weekly_extra_metrics}}
{{> mwr_weekly_from_carried}}
),
{{> mwr_weekly_capped}}
{{> mwr_weekly_final_rows}}
