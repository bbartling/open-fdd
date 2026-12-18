-- GENERATED COPY of sql/analytics/fragments/mech_bins_oat_binned.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
coverage AS (
  SELECT equipment_id, SUM(d_ms) AS valid_ms, MAX(t) - MIN(t) AS span_ms
  FROM dur
  GROUP BY equipment_id
),
oat_and_on AS (
  SELECT os.equipment_id, o.t, 1 AS src, o.value AS oat, CAST(NULL AS BIGINT) AS d_ms
  FROM win o
  JOIN oatsrc os ON os.point_key = o.point_key
  UNION ALL
  SELECT d.equipment_id, d.t, 2 AS src, CAST(NULL AS DOUBLE PRECISION) AS oat, d.d_ms
  FROM dur d
  WHERE d.on_flag = 1 AND d.d_ms > 0
),
oat_grouped AS (
  SELECT equipment_id, t, src, oat, d_ms,
         COUNT(oat) OVER (PARTITION BY equipment_id ORDER BY t, src ROWS UNBOUNDED PRECEDING) AS grp
  FROM oat_and_on
),
oat_carried AS (
  SELECT equipment_id, t, src, d_ms,
         MAX(oat) OVER (PARTITION BY equipment_id, grp) AS oat,
         MAX(CASE WHEN src = 1 THEN t END) OVER (PARTITION BY equipment_id, grp) AS oat_t
  FROM oat_grouped
)
