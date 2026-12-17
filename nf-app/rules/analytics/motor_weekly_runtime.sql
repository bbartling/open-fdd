-- GENERATED COPY of sql/analytics/motor_weekly_runtime.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Weekly motor run hours: on_ms counts samples with normalized command/status > 5% and valid interval.
WITH {{> mwr_src_chosen_series}},
{{> mwr_week_occ_slots}},
{{> mwr_counted_on_ms}},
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
{{> mwr_weekly_from_carried}}
),
{{> mwr_weekly_capped}}
{{> mwr_weekly_final_rows}}
