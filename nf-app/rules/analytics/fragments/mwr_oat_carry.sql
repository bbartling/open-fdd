-- GENERATED COPY of sql/analytics/fragments/mwr_oat_carry.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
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
  SELECT equipment_id, role, family, t, week_ms, occ_flag,
         CAST(COALESCE(on_ms, 0) AS BIGINT) AS on_ms,
         2 AS src,
         CAST(NULL AS DOUBLE PRECISION) AS oat
  FROM counted
  WHERE week_ms IS NOT NULL
  UNION ALL
  SELECT equipment_id,
         CAST(NULL AS VARCHAR) AS role,
         CAST(NULL AS VARCHAR) AS family,
         t,
         CAST(NULL AS BIGINT) AS week_ms,
         CAST(NULL AS INTEGER) AS occ_flag,
         CAST(0 AS BIGINT) AS on_ms,
         1 AS src,
         value AS oat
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
)
