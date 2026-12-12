-- GENERATED COPY of sql/analytics/zone_satisfied_fraction.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- Zone satisfied fraction: per grid timestamp, the share (0-1) of a site's VAV zones whose air temperature is inside the
-- zone band (SCHED-MOTOR-OFFHRS input). Portable SQL: PostgreSQL / TimescaleDB, DuckDB and SQLite >= 3.28 (no extensions).
-- Rendered by open_fdd.analytics.sql_zone_fraction.render_zone_fraction_sql and by hooks/lib/sql-analytics.js: the
-- placeholders become checked literals: {lo} / {hi} the band in degC (inclusive), {max_gap_ms} the longest age of a
-- usable sample (MAX_GAP_HOURS, 1.0 h = 3600000 ms, the run-proof convention of sql/fdd/run_proof.json), {min_valid} the fewest
-- valid zones that may decide a time step (an integer >= 1: ceil(min_valid_share * n_zones), n_zones being the zones the scope
-- serves, computed once by the renderers with a 1e-9 guard against float error; see min_valid_zones).
--
-- The caller provides two relations (session temp tables; the hook builds them on Node DuckDB and on Timescale):
--   zsf_sample (zone_key TEXT, ts_ms BIGINT, value DOUBLE PRECISION)   zone_air_temperature of each VAV zone, degC, finite
--   zsf_grid   (t_ms BIGINT)                                           the timestamps to answer for (UTC epoch ms)
--
-- Same rows as open_fdd.analytics.sql_zone_fraction.zone_satisfied_fraction_pandas:
--   * a zone is VALID at t when its latest sample at or before t is no older than {max_gap_ms} (as-of backward);
--   * two samples of one zone at one instant are averaged;
--   * a valid zone is satisfied when {lo} <= value <= {hi} (both edges inclusive);
--   * zone_satisfied_fraction = satisfied / valid, NULL when n_valid < {min_valid} (too few zones report: unknown, never 0 or 1);
--   * n_valid and n_satisfied are returned for diagnostics.
-- A zone with no samples is not a zone here: it is absent from zsf_sample.
-- One window as-of per zone, not a range join (a range join plans as a nested loop, grid x every sample, #1927): the distinct
-- grid times (tag 1) of every zone are unioned with that zone's averaged samples (tag 0, so a sample sorts before a grid time
-- at the same instant: <=). A running MAX of the sample time, ordered by (time, tag), is the latest sample at or before each
-- grid time; it joins back to the sample on equality. A zone is valid only while that sample is no older than {max_gap_ms};
-- a zone with no sample yet, or a stale one, is not valid (value NULL). A duplicate grid timestamp counts once.
WITH g AS (
  SELECT DISTINCT t_ms FROM zsf_grid
),
one AS (
  SELECT zone_key, ts_ms, AVG(value) AS value
  FROM zsf_sample
  WHERE value IS NOT NULL
  GROUP BY zone_key, ts_ms
),
zones AS (
  SELECT DISTINCT zone_key FROM one
),
ev AS (
  SELECT zone_key, ts_ms AS asof_t, 0 AS asof_kind FROM one
  UNION ALL
  SELECT z.zone_key, g.t_ms AS asof_t, 1 AS asof_kind FROM g CROSS JOIN zones z
),
run AS (
  SELECT zone_key, asof_t, asof_kind,
         MAX(CASE WHEN asof_kind = 0 THEN asof_t END)
           OVER (PARTITION BY zone_key ORDER BY asof_t, asof_kind ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS last_ts
  FROM ev
),
valid AS (
  SELECT r.asof_t AS t_ms, r.zone_key, o.value
  FROM run r
  JOIN one o ON o.zone_key = r.zone_key AND o.ts_ms = r.last_ts
  WHERE r.asof_kind = 1 AND r.asof_t - r.last_ts <= {max_gap_ms}
)
SELECT g.t_ms,
       COUNT(v.zone_key) AS n_valid,
       SUM(CASE WHEN v.value >= {lo} AND v.value <= {hi} THEN 1 ELSE 0 END) AS n_satisfied,
       CASE WHEN COUNT(v.zone_key) < {min_valid} THEN NULL
            ELSE 1.0 * SUM(CASE WHEN v.value >= {lo} AND v.value <= {hi} THEN 1 ELSE 0 END) / COUNT(v.zone_key) END AS zone_satisfied_fraction
FROM g
LEFT JOIN valid v ON v.t_ms = g.t_ms
GROUP BY g.t_ms
ORDER BY g.t_ms
