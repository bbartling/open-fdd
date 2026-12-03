-- GENERATED COPY of sql/analytics/box_plot_stats.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Box-plot statistics per series, with a fan-running filter (RCx Analytics VAV / AHU box plots). Portable SQL:
-- PostgreSQL / TimescaleDB, DuckDB and SQLite >= 3.25 (no percentile function, no extensions).
-- Rendered by open_fdd.analytics.sql_box_plot.render_box_stats_sql. Placeholders: {site_id}, {role_filter} (the roles
-- to plot), {equipment_filter}, {window_filter}, {ts_ms}, {use_filter} (1 = fan-running filter on), {proof_map},
-- {proof_roles}, {proof_threshold}, {max_gap_ms}.
--
-- One row per (equipment_id, role, point_key) series (the site is one literal): n (samples used), n_total (valid samples
-- before the filter), min, p25, median, p75, max, mean, iqr, whisker_lo / whisker_hi (most extreme samples inside the Tukey
-- fences p25 - 1.5 iqr and p75 + 1.5 iqr), n_outliers (samples outside the fences), filter_status, n_filtered_out.
-- Fewer than 5 samples: the statistics are NULL. NULL and NaN samples are excluded before counting.
-- Percentiles are linear interpolation type 7, h = (n - 1) p over the values ordered by value, ts_ms, point_key
-- (pandas quantile, Postgres percentile_cont, DuckDB quantile_cont); done once here with ROW_NUMBER, so SQLite works.
-- Quarters use integer arithmetic: m = (n - 1) q, index m div 4 + 1, fraction (m mod 4) / 4. Rounding to 6 decimals
-- is done by the caller.
--
-- Fan-running filter (sql/fdd/run_proof.json): {proof_map} is (equipment_id, carrier_id, assumed): the equipment that
-- carries each equipment's run proof (itself, or its feeder, resolved in the model) and 1 when the feeder was assumed as
-- the site's only AHU; {proof_roles} is (role, rnk), status roles first, then command roles. The proof point is the
-- carrier's best-ranked bound point (ties by point_key). A sample is kept when the latest proof sample at or before it,
-- no older than max_gap_ms, is above the threshold. A carrier without a proof point leaves the equipment unfiltered
-- (no_run_proof_unfiltered); filter_status is off, filtered, assumed_single_ahu or no_run_proof_unfiltered.
WITH proof_map AS (
{proof_map}
),
proof_roles AS (
{proof_roles}
),
proof_pt AS (
  SELECT equipment_id, point_key, assumed
  FROM (
    SELECT m.equipment_id, p.point_key, m.assumed,
           ROW_NUMBER() OVER (PARTITION BY m.equipment_id ORDER BY r.rnk, p.point_key) AS rn
    FROM proof_map m
    JOIN fdd.point p ON p.site_id = {site_id} AND p.equipment_id = m.carrier_id
    JOIN proof_roles r ON r.role = p.role
  ) x
  WHERE rn = 1
),
proof_s AS (
  SELECT pp.equipment_id, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
  FROM proof_pt pp
  JOIN fdd.input_sample s ON s.site_id = {site_id} AND s.point_key = pp.point_key
  WHERE s.value IS NOT NULL AND s.value - s.value = 0
),
win AS (
  SELECT equipment_id, role, point_key, t, value
  FROM (
    SELECT p.equipment_id, p.role, s.point_key, {ts_ms} AS t, CAST(s.value AS DOUBLE PRECISION) AS value
    FROM fdd.input_sample s
    JOIN fdd.point p ON p.site_id = s.site_id AND p.point_key = s.point_key
    WHERE s.site_id = {site_id} AND p.equipment_id IS NOT NULL{role_filter}{equipment_filter}
      AND s.value IS NOT NULL AND s.value - s.value = 0
  ) q
  WHERE 1 = 1{window_filter}
),
aligned AS (
  SELECT w.equipment_id, w.role, w.point_key, w.t, w.value,
         (SELECT MAX(ps.t) FROM proof_s ps
          WHERE ps.equipment_id = w.equipment_id AND ps.t <= w.t AND ps.t >= w.t - {max_gap_ms}) AS pt
  FROM win w
),
flagged AS (
  SELECT a.equipment_id, a.role, a.point_key, a.t, a.value,
         CASE WHEN {use_filter} = 0 THEN 'off'
              WHEN pp.equipment_id IS NULL THEN 'no_run_proof_unfiltered'
              WHEN pp.assumed = 1 THEN 'assumed_single_ahu'
              ELSE 'filtered' END AS filter_status,
         CASE WHEN {use_filter} = 0 OR pp.equipment_id IS NULL THEN 1
              WHEN (SELECT MAX(ps.value) FROM proof_s ps WHERE ps.equipment_id = a.equipment_id AND ps.t = a.pt) > {proof_threshold}
              THEN 1 ELSE 0 END AS keep
  FROM aligned a
  LEFT JOIN proof_pt pp ON pp.equipment_id = a.equipment_id
),
tot AS (
  SELECT equipment_id, role, point_key, MAX(filter_status) AS filter_status, COUNT(*) AS n_total,
         SUM(CASE WHEN keep = 1 THEN 0 ELSE 1 END) AS n_filtered_out
  FROM flagged
  GROUP BY equipment_id, role, point_key
),
ranked AS (
  SELECT equipment_id, role, point_key, t, value,
         ROW_NUMBER() OVER (PARTITION BY equipment_id, role, point_key ORDER BY value, t, point_key) AS rn,
         COUNT(*) OVER (PARTITION BY equipment_id, role, point_key) AS n
  FROM flagged
  WHERE keep = 1
),
idx AS (
  SELECT equipment_id, role, point_key, value, rn, n,
         CAST(((n - 1) - (n - 1) % 4) / 4 AS INTEGER) + 1 AS lo1, ((n - 1) % 4) * 0.25 AS fr1,
         CAST(((n - 1) * 2 - ((n - 1) * 2) % 4) / 4 AS INTEGER) + 1 AS lo2, (((n - 1) * 2) % 4) * 0.25 AS fr2,
         CAST(((n - 1) * 3 - ((n - 1) * 3) % 4) / 4 AS INTEGER) + 1 AS lo3, (((n - 1) * 3) % 4) * 0.25 AS fr3
  FROM ranked
),
q AS (
  SELECT equipment_id, role, point_key, MAX(n) AS n, MIN(value) AS mn, MAX(value) AS mx, AVG(value) AS mean,
         MAX(fr1) AS fr1, MAX(fr2) AS fr2, MAX(fr3) AS fr3,
         MAX(CASE WHEN rn = lo1 THEN value END) AS a1, MAX(CASE WHEN rn = lo1 + 1 THEN value END) AS b1,
         MAX(CASE WHEN rn = lo2 THEN value END) AS a2, MAX(CASE WHEN rn = lo2 + 1 THEN value END) AS b2,
         MAX(CASE WHEN rn = lo3 THEN value END) AS a3, MAX(CASE WHEN rn = lo3 + 1 THEN value END) AS b3
  FROM idx
  GROUP BY equipment_id, role, point_key
  HAVING MAX(n) >= 5
),
pc AS (
  SELECT equipment_id, role, point_key, n, mn, mx, mean,
         a1 + fr1 * (COALESCE(b1, a1) - a1) AS p25,
         a2 + fr2 * (COALESCE(b2, a2) - a2) AS med,
         a3 + fr3 * (COALESCE(b3, a3) - a3) AS p75
  FROM q
),
fence AS (
  SELECT equipment_id, role, point_key, n, mn, mx, mean, p25, med, p75, p75 - p25 AS iqr,
         p25 - 1.5 * (p75 - p25) AS lo_f, p75 + 1.5 * (p75 - p25) AS hi_f
  FROM pc
),
wh AS (
  SELECT f.equipment_id, f.role, f.point_key,
         MIN(CASE WHEN r.value >= f.lo_f THEN r.value END) AS whisker_lo,
         MAX(CASE WHEN r.value <= f.hi_f THEN r.value END) AS whisker_hi,
         SUM(CASE WHEN r.value < f.lo_f OR r.value > f.hi_f THEN 1 ELSE 0 END) AS n_outliers
  FROM fence f
  JOIN ranked r ON r.equipment_id = f.equipment_id AND r.role = f.role AND r.point_key = f.point_key
  GROUP BY f.equipment_id, f.role, f.point_key
),
used AS (
  SELECT equipment_id, role, point_key, COUNT(*) AS n
  FROM ranked
  GROUP BY equipment_id, role, point_key
)
SELECT {site_id} AS site_id, t.equipment_id, t.role, t.point_key, COALESCE(u.n, 0) AS n, t.n_total,
       f.mn AS min, f.p25, f.med AS median, f.p75, f.mx AS max, f.mean, f.iqr,
       w.whisker_lo, w.whisker_hi, w.n_outliers, t.filter_status, t.n_filtered_out
FROM tot t
LEFT JOIN used u ON u.equipment_id = t.equipment_id AND u.role = t.role AND u.point_key = t.point_key
LEFT JOIN fence f ON f.equipment_id = t.equipment_id AND f.role = t.role AND f.point_key = t.point_key
LEFT JOIN wh w ON w.equipment_id = t.equipment_id AND w.role = t.role AND w.point_key = t.point_key
ORDER BY t.equipment_id, t.role, t.point_key
