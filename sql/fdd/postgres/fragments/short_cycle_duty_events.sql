-- Short-cycle duty parsing: nb through ev ({{> short_cycle_duty_events}}).
-- Requires proof CTE from pick + h.
nb AS (
  -- valid proof samples only; neighbours are the previous / next valid sample
  SELECT
    equipment_id,
    timestamp_utc,
    epoch_s,
    CASE WHEN v < 0.0 THEN 0.0 WHEN v >= 1.0 THEN 1.0 ELSE v END AS u,
    CASE WHEN v <= 0.05 THEN 0 WHEN v >= 0.95 THEN 2 ELSE 1 END AS cls,
    LAG(CASE WHEN v <= 0.05 THEN 0 WHEN v >= 0.95 THEN 2 ELSE 1 END)
      OVER (PARTITION BY equipment_id ORDER BY epoch_s) AS prev_cls,
    LEAD(CASE WHEN v <= 0.05 THEN 0 WHEN v >= 0.95 THEN 2 ELSE 1 END)
      OVER (PARTITION BY equipment_id ORDER BY epoch_s) AS next_cls,
    epoch_s - LAG(epoch_s) OVER (PARTITION BY equipment_id ORDER BY epoch_s) AS dt_back,
    LEAD(epoch_s) OVER (PARTITION BY equipment_id ORDER BY epoch_s) - epoch_s AS dt_fwd
  FROM proof
  WHERE v IS NOT NULL
),
runs AS (
  SELECT
    nb.*,
    -- a gap longer than MAX_GAP_HOURS breaks the sequence: nothing is known across it
    CASE WHEN dt_back IS NULL OR dt_back > {{MAX_GAP_HOURS}} * 3600.0 THEN 1 ELSE 0 END AS brk,
    CASE WHEN dt_fwd IS NOT NULL AND dt_fwd > 0.0 AND dt_fwd <= {{MAX_GAP_HOURS}} * 3600.0 THEN dt_fwd ELSE 0.0 END AS held_s,
    CASE WHEN dt_fwd IS NOT NULL AND dt_fwd <= {{MAX_GAP_HOURS}} * 3600.0 AND next_cls = 0 THEN 1 ELSE 0 END AS off_next,
    CASE WHEN dt_fwd IS NOT NULL AND dt_fwd > {{MAX_INTERVAL_SECONDS}} AND dt_fwd <= {{MAX_GAP_HOURS}} * 3600.0 THEN 1 ELSE 0 END AS coarse
  FROM nb
),
pos AS (
  -- non-off samples; a run is a sequence of them with no off sample and no gap
  SELECT
    runs.*,
    CASE WHEN brk = 1 OR prev_cls = 0 THEN 1 ELSE 0 END AS run_start,
    CASE WHEN brk = 0 AND prev_cls = 0 THEN 1 ELSE 0 END AS seen_rise,
    CASE WHEN cls = 1 AND (brk = 1 OR prev_cls <> 1) THEN 1 ELSE 0 END AS chain_start
  FROM runs
  WHERE cls > 0
),
chains AS (
  SELECT
    pos.*,
    SUM(chain_start) OVER (PARTITION BY equipment_id ORDER BY epoch_s ROWS UNBOUNDED PRECEDING) AS chain_id
  FROM pos
),
chain_pos AS (
  -- k: position of a partial sample in its chain of consecutive partial samples
  SELECT
    chains.*,
    ROW_NUMBER() OVER (PARTITION BY equipment_id, chain_id, cls ORDER BY epoch_s) - 1 AS k,
    MAX(CASE WHEN chain_start = 1 THEN run_start ELSE 0 END) OVER (PARTITION BY equipment_id, chain_id) AS chain_at_run_start
  FROM chains
),
closing AS (
  -- a partial sample closes the open cycle unless it opened that cycle itself
  SELECT
    chain_pos.*,
    CASE
      WHEN cls = 1 AND chain_at_run_start = 1 AND k % 2 = 1 THEN 1
      WHEN cls = 1 AND chain_at_run_start = 0 AND k % 2 = 0 THEN 1
      ELSE 0
    END AS closes
  FROM chain_pos
),
opens AS (
  SELECT
    closing.*,
    CASE
      WHEN run_start = 1 THEN 1
      WHEN LAG(closes) OVER (PARTITION BY equipment_id ORDER BY epoch_s) = 1 THEN 1
      ELSE 0
    END AS cycle_start
  FROM closing
),
cycles AS (
  SELECT
    opens.*,
    CASE WHEN cycle_start = 1 AND (run_start = 0 OR seen_rise = 1) THEN 1 ELSE 0 END AS start_evt,
    SUM(cycle_start) OVER (PARTITION BY equipment_id ORDER BY epoch_s ROWS UNBOUNDED PRECEDING) AS cycle_id
  FROM opens
),
cycle_sum AS (
  SELECT
    equipment_id,
    MAX(timestamp_utc) AS end_ts,
    MAX(start_evt) AS seen_start,
    MAX(CASE WHEN closes = 1 OR off_next = 1 THEN 1 ELSE 0 END) AS seen_stop,
    SUM(u * held_s) AS on_s
  FROM cycles
  GROUP BY equipment_id, cycle_id
),
ev AS (
  SELECT
    r.equipment_id,
    r.timestamp_utc,
    r.epoch_s,
    r.coarse,
    COALESCE(c.start_evt, 0) AS start_evt,
    CASE WHEN s.equipment_id IS NOT NULL THEN 1 ELSE 0 END AS short_evt
  FROM runs r
  LEFT JOIN cycles c
    ON c.equipment_id = r.equipment_id AND c.timestamp_utc = r.timestamp_utc
  LEFT JOIN cycle_sum s
    ON s.equipment_id = r.equipment_id AND s.end_ts = r.timestamp_utc
   AND s.seen_start = 1 AND s.seen_stop = 1 AND s.on_s < {{MIN_ON_SECONDS}}
)
