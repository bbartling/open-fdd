-- GENERATED COPY of sql/analytics/zone_percentile_band.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Zone temperature percentile band: per time bucket, how many zones report and their 10th / 50th / 90th percentile
-- (the Overview all-zones chart). Portable SQL: PostgreSQL / TimescaleDB, DuckDB and SQLite >= 3.25 (no percentile
-- function, no extensions). Rendered by open_fdd.analytics.sql_zone_band.render_zone_band_sql and by
-- hooks/lib/sql-analytics.js; the placeholders become checked literals: {bucket_ms} the bucket width in ms, {min_zones}
-- the fewest zones that make a band (5).
--
-- The caller provides one relation (a session temp table):
--   zb_sample (zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION)   zone_air_temperature of each zone, degC, finite
--
-- Same rows as open_fdd.analytics.sql_zone_band.zone_band_pandas:
--   * a sample belongs to the bucket ts_ms - ts_ms % {bucket_ms} (UTC epoch ms, bucket start);
--   * the samples of one zone in one bucket are averaged: a zone counts once per bucket;
--   * n = zones reporting in the bucket; with fewer than {min_zones} the percentiles are NULL (no band);
--   * percentiles are linear interpolation type 7, h = (n - 1) p over the zone values ordered by value, zone_key
--     (pandas quantile, Postgres percentile_cont, DuckDB quantile_cont), as in box_plot_stats.sql. p = q / 10 with integer
--     arithmetic: m = (n - 1) q, index m div 10 + 1, fraction (m mod 10) / 10, q = 1, 5, 9. Rounding is the caller's.
-- All values are degC; the band is never converted here (display units are the browser's job).
WITH zone_t AS (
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
SELECT t_ms, n,
       CASE WHEN n >= {min_zones} THEN a1 + fr1 * (COALESCE(b1, a1) - a1) END AS p10,
       CASE WHEN n >= {min_zones} THEN a5 + fr5 * (COALESCE(b5, a5) - a5) END AS p50,
       CASE WHEN n >= {min_zones} THEN a9 + fr9 * (COALESCE(b9, a9) - a9) END AS p90
FROM q
ORDER BY t_ms
