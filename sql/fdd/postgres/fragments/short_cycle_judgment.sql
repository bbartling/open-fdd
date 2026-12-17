-- SHORT-CYCLE: trailing-hour starts/short cycles and forward hold ({{> short_cycle_judgment}}). Needs ev from duty events.
win AS (
  SELECT
    equipment_id,
    timestamp_utc,
    SUM(start_evt) OVER (PARTITION BY equipment_id ORDER BY epoch_s RANGE BETWEEN 3599.999 PRECEDING AND CURRENT ROW) AS starts_h,
    SUM(short_evt) OVER (PARTITION BY equipment_id ORDER BY epoch_s RANGE BETWEEN 3599.999 PRECEDING AND CURRENT ROW) AS short_h,
    MAX(coarse) OVER (PARTITION BY equipment_id ORDER BY epoch_s RANGE BETWEEN 3599.999 PRECEDING AND CURRENT ROW) AS coarse_h
  FROM ev
),
judged AS (
  SELECT
    equipment_id,
    timestamp_utc,
    coarse_h,
    CASE WHEN starts_h > {{MAX_STARTS_PER_HOUR}} OR short_h >= {{MIN_SHORT_CYCLES}} THEN 1 ELSE 0 END AS raw_fault
  FROM win
),
held AS (
  -- forward sample-and-hold over every history row (the last row and a gap longer than MAX_GAP_HOURS hold nothing)
  SELECT
    equipment_id,
    timestamp_utc,
    LEAD(epoch_s) OVER (PARTITION BY equipment_id ORDER BY epoch_s) - epoch_s AS dt_seconds
  FROM h
),
final AS (
  SELECT
    hd.equipment_id,
    hd.timestamp_utc,
    CASE
      WHEN j.equipment_id IS NULL THEN 0.0
      WHEN j.coarse_h = 1 AND j.raw_fault = 0 THEN 0.0
      WHEN hd.dt_seconds IS NULL OR hd.dt_seconds <= 0.0 OR hd.dt_seconds > ({{MAX_GAP_HOURS}} * 3600.0) THEN 0.0
      ELSE hd.dt_seconds
    END AS held_seconds,
    COALESCE(j.raw_fault, 0) AS confirmed,
    CASE WHEN j.coarse_h = 1 AND j.raw_fault = 1 THEN 1 ELSE 0 END AS floor_fault
  FROM held hd
  LEFT JOIN judged j
    ON j.equipment_id = hd.equipment_id AND j.timestamp_utc = hd.timestamp_utc
)
