-- GENERATED COPY of sql/analytics/fragments/mwr_oat_weekly_tail.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
oatsrc AS (
{oats}
),
oat_win AS (
  SELECT os.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN oatsrc os ON os.point_key = s.point_key
  WHERE s.site_id = {site_id}
),
stream AS (
  SELECT equipment_id, role, family, t, week_ms, occ_flag, on_ms, 2 AS src, CAST(NULL AS DOUBLE PRECISION) AS oat
  FROM counted
  WHERE week_ms IS NOT NULL
  UNION ALL
  SELECT equipment_id, NULL, NULL, t, NULL, NULL, NULL, 1, value
  FROM oat_win
  WHERE 1 = 1{window_filter}
),
grouped AS (
  SELECT equipment_id, role, family, t, week_ms, occ_flag, on_ms, src, oat,
         COUNT(oat) OVER (PARTITION BY equipment_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
),
carried AS (
  SELECT equipment_id, role, family, t, week_ms, occ_flag, on_ms, src,
         MAX(oat) OVER (PARTITION BY equipment_id, grp) AS oat,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY equipment_id, grp) AS oat_t
  FROM grouped
),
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
