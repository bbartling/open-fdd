-- GENERATED COPY of sql/analytics/fragments/zsf_asof_plumbing.sql by scripts/nf/sync_shared.py: edit the source, then re-run the script.
-- As-of backward validity for zone samples on the grid (portable window logic).
g AS (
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
