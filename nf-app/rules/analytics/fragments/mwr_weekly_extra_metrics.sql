-- GENERATED COPY of sql/analytics/fragments/mwr_weekly_extra_metrics.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
       COUNT(*) AS n_samples,
       CASE WHEN MAX(t) - MIN(t) < 518400000 THEN 1 ELSE 0 END AS partial_week,
       AVG(CASE WHEN on_ms > 0 AND oat IS NOT NULL AND t - oat_t <= {max_gap_ms} THEN oat END) AS avg_oat_c,
       CASE WHEN {use_occ} = 1 THEN SUM(CASE WHEN occ_flag = 1 THEN on_ms ELSE 0 END) / 3600000.0 END AS in_hours
