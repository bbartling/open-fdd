-- Shared SV sweep preamble through valid samples (include marker required: {{> sv_sweep_through_valid}}).
-- Needs history + sensor_history; prior_groups breaks on {{SWEEP_SEGMENT_GAP_SECONDS}} (MAX_SILENCE_SECONDS or SV-RATE MAX_GAP_HOURS).
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
base_proof AS (
  SELECT h.*,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN h.operating_status > 0.05 THEN 1 ELSE 0 END AS energized
  FROM history h
),
equipment_summary AS (
  SELECT equipment_id,
    MAX(EXTRACT(EPOCH FROM timestamp_utc)) AS observed_end_epoch,
    100.0 * AVG(energized) AS coverage_pct
  FROM base_proof
  GROUP BY equipment_id
),
sensor_series AS (
  SELECT equipment_id, series_id, sensor_role
  FROM sensor_history
  WHERE sensor_role IN ({{ASSESSABLE_ROLES}})
  GROUP BY equipment_id, series_id, sensor_role
),
-- #1631: bounded as-of proof per (equipment, sample time) with window functions (no correlated subquery, so it scales on
-- PostgreSQL / TimescaleDB): proof rows and the distinct sample times of one equipment are interleaved in time order
-- (a proof row sorts before a sample at the same instant); a running count of proof rows tags every sample with the
-- latest proof row at or before it; that row's proof is used when it is less than MAX_GAP_HOURS older than the sample.
sample_times AS (
  SELECT DISTINCT equipment_id, timestamp_utc, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds
  FROM sensor_history
  WHERE value IS NOT NULL
    AND sensor_role IN ({{ASSESSABLE_ROLES}})
),
proof_stream AS (
  SELECT equipment_id, timestamp_utc, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds, 0 AS stream_kind, energized
  FROM base_proof
  UNION ALL
  SELECT equipment_id, timestamp_utc, epoch_seconds, 1 AS stream_kind, NULL AS energized
  FROM sample_times
),
proof_tagged AS (
  SELECT proof_stream.*,
    SUM(CASE WHEN stream_kind = 0 THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id ORDER BY epoch_seconds, stream_kind ROWS UNBOUNDED PRECEDING) AS proof_group
  FROM proof_stream
),
proof_carried AS (
  SELECT proof_tagged.*,
    MAX(CASE WHEN stream_kind = 0 THEN epoch_seconds END) OVER (PARTITION BY equipment_id, proof_group) AS proof_epoch,
    MAX(CASE WHEN stream_kind = 0 THEN energized END) OVER (PARTITION BY equipment_id, proof_group) AS proof_energized
  FROM proof_tagged
),
proof_asof AS (
  SELECT equipment_id, timestamp_utc,
    CASE WHEN proof_epoch IS NOT NULL AND proof_epoch > epoch_seconds - {{MAX_GAP_HOURS}} * 3600.0
      THEN proof_energized ELSE NULL END AS energized
  FROM proof_carried
  WHERE stream_kind <> 0  -- same as = 1 here, but PostgreSQL then expects many rows and hash-joins them
),
-- The sweep mask is computed once per (role, unit) pair: the per-row helper was the sweep's main cost. The
-- MAX(CASE ...) / GROUP BY (portable, no BOOL_OR) keeps the planner from pushing the helper back down to every sensor_history row.
sweep_mask AS (
  SELECT sensor_role, unit, MAX(CASE WHEN fdd.sweep_assessable_sql_role(sensor_role, unit) THEN 1 ELSE 0 END) = 1 AS assessable
  FROM (SELECT DISTINCT sensor_role, unit FROM sensor_history WHERE sensor_role IN ({{ASSESSABLE_ROLES}})) pairs
  GROUP BY sensor_role, unit
),
sensor_rows AS (
  SELECT s.equipment_id, s.series_id, s.sensor_role, s.timestamp_utc,
    CASE WHEN hs.observed_end_epoch IS NULL OR MAX(EXTRACT(EPOCH FROM s.timestamp_utc)) OVER (PARTITION BY s.equipment_id) > hs.observed_end_epoch
      THEN MAX(EXTRACT(EPOCH FROM s.timestamp_utc)) OVER (PARTITION BY s.equipment_id) ELSE hs.observed_end_epoch END AS observed_end_epoch,
    -- #1631: the proof of a sample is the latest proof row at or before it, held for at most MAX_GAP_HOURS (proof_asof).
    -- No such row (or a NULL proof) is UNKNOWN: it cannot create a fault. With the gate off every sample is eligible.
    COALESCE(pa.energized, CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 ELSE 0 END) AS energized,
    COALESCE(hs.coverage_pct, 100.0) AS coverage_pct,
    EXTRACT(EPOCH FROM s.timestamp_utc) AS epoch_seconds,
    CASE WHEN m.assessable THEN CAST(s.value AS DOUBLE PRECISION) ELSE NULL END AS value
  FROM sensor_history s
  LEFT JOIN sweep_mask m
    ON m.sensor_role IS NOT DISTINCT FROM s.sensor_role AND m.unit IS NOT DISTINCT FROM s.unit
  LEFT JOIN equipment_summary hs
    ON hs.equipment_id = s.equipment_id
  LEFT JOIN proof_asof pa
    ON pa.equipment_id = s.equipment_id AND pa.timestamp_utc = s.timestamp_utc
  WHERE s.value IS NOT NULL
    AND s.sensor_role IN ({{ASSESSABLE_ROLES}})
),
prior AS (
  SELECT sensor_rows.*,
    LAG(value) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds) AS previous_value,
    COALESCE(LEAD(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds), observed_end_epoch) AS next_epoch,
    LAG(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds) AS previous_epoch
  FROM sensor_rows
),
prior_groups AS (
  SELECT prior.*,
    SUM(CASE WHEN value IS NULL OR previous_value IS NULL OR previous_epoch IS NULL OR epoch_seconds - previous_epoch > {{SWEEP_SEGMENT_GAP_SECONDS}} THEN 1 ELSE 0 END)
      OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds ROWS UNBOUNDED PRECEDING) AS data_segment
  FROM prior
),
valid AS (
  SELECT * FROM prior_groups WHERE value IS NOT NULL
)
