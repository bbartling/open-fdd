-- SHORT-CYCLE: trailing-hour starts or short on-times exceed limits
WITH {{> short_cycle_proof_chain}},
{{> short_cycle_duty_events}},
win AS (
  SELECT equipment_id, timestamp_utc,
    SUM(start_evt) OVER (PARTITION BY equipment_id ORDER BY epoch_s RANGE BETWEEN 3599.999 PRECEDING AND CURRENT ROW) AS starts_h,
    SUM(short_evt) OVER (PARTITION BY equipment_id ORDER BY epoch_s RANGE BETWEEN 3599.999 PRECEDING AND CURRENT ROW) AS short_h,
    MAX(coarse) OVER (PARTITION BY equipment_id ORDER BY epoch_s RANGE BETWEEN 3599.999 PRECEDING AND CURRENT ROW) AS coarse_h
  FROM ev
),
judged AS (
  SELECT equipment_id, timestamp_utc, coarse_h,
    CASE WHEN starts_h > {{MAX_STARTS_PER_HOUR}} OR short_h >= {{MIN_SHORT_CYCLES}} THEN 1 ELSE 0 END AS raw_fault
  FROM win
),
{{> short_cycle_hold_output}}
