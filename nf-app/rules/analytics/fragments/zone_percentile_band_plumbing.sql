-- GENERATED COPY of sql/analytics/fragments/zone_percentile_band_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
zone_t AS (
  SELECT zone_key, ts_ms - ts_ms % {bucket_ms} AS t_ms, AVG(value) AS value
  FROM zb_sample
  WHERE value IS NOT NULL
  GROUP BY zone_key, ts_ms - ts_ms % {bucket_ms}
),
ranked AS (
  SELECT t_ms, value,
         ROW_NUMBER() OVER (PARTITION BY t_ms ORDER BY value, zone_key) AS rn,
         COUNT(*) OVER (PARTITION BY t_ms) AS n
  FROM zone_t
),
idx AS (
  SELECT t_ms, value, rn, n,
         CAST(((n - 1) - (n - 1) % 10) / 10 AS INTEGER) + 1 AS lo1, ((n - 1) % 10) * 0.1 AS fr1,
         CAST(((n - 1) * 5 - ((n - 1) * 5) % 10) / 10 AS INTEGER) + 1 AS lo5, (((n - 1) * 5) % 10) * 0.1 AS fr5,
         CAST(((n - 1) * 9 - ((n - 1) * 9) % 10) / 10 AS INTEGER) + 1 AS lo9, (((n - 1) * 9) % 10) * 0.1 AS fr9
  FROM ranked
),
q AS (
  SELECT t_ms, MAX(n) AS n,
         MAX(fr1) AS fr1, MAX(fr5) AS fr5, MAX(fr9) AS fr9,
         MAX(CASE WHEN rn = lo1 THEN value END) AS a1, MAX(CASE WHEN rn = lo1 + 1 THEN value END) AS b1,
         MAX(CASE WHEN rn = lo5 THEN value END) AS a5, MAX(CASE WHEN rn = lo5 + 1 THEN value END) AS b5,
         MAX(CASE WHEN rn = lo9 THEN value END) AS a9, MAX(CASE WHEN rn = lo9 + 1 THEN value END) AS b9
  FROM idx
  GROUP BY t_ms
)
