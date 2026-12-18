-- GENERATED COPY of sql/analytics/fragments/bas_vs_web_points_carry_chain.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
pairs AS (
{pairs}
),
bas AS (
  SELECT p.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.bas_key = s.point_key
  WHERE s.site_id = {site_id}
),
web AS (
  SELECT p.equipment_id, p.max_age_ms, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM fdd.input_sample s
  JOIN pairs p ON p.web_key = s.point_key
  WHERE s.site_id = {site_id}
),
stream AS (
  SELECT equipment_id, t, 2 AS src, value AS bas, CAST(NULL AS DOUBLE PRECISION) AS web
  FROM bas
  WHERE 1 = 1{window_filter}
  UNION ALL
  SELECT w.equipment_id, w.t, 1, NULL, w.value
  FROM web w
  WHERE 1 = 1{web_window_filter}
),
grouped AS (
  SELECT equipment_id, t, src, bas, web,
         COUNT(web) OVER (PARTITION BY equipment_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM stream
),
carried AS (
  SELECT equipment_id, t, src, bas,
         MAX(web) OVER (PARTITION BY equipment_id, grp) AS web,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY equipment_id, grp) AS web_t
  FROM grouped
)
