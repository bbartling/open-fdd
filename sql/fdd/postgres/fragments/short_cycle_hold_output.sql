-- SHORT-CYCLE forward hold and assessment rollup ({{> short_cycle_hold_output}}). Needs base, h, pick.
held AS (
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
SELECT
  p.equipment_id,
  CASE WHEN p.proof_kind = 0 OR COALESCE(a.covered_s, 0.0) <= 0.0 THEN NULL ELSE CAST(a.fault_s / 3600.0 AS DOUBLE PRECISION) END AS fault_hours,
  CASE WHEN p.proof_kind = 0 OR COALESCE(a.covered_s, 0.0) <= 0.0 THEN 0.0 ELSE CAST(a.covered_s / 3600.0 AS DOUBLE PRECISION) END AS covered_hours,
  CASE WHEN p.proof_kind = 0 OR COALESCE(a.covered_s, 0.0) <= 0.0 THEN NULL ELSE CAST(100.0 * a.fault_s / a.covered_s AS DOUBLE PRECISION) END AS fault_pct,
  CASE
    WHEN p.proof_kind = 0 THEN 'no_run_status'
    WHEN COALESCE(a.covered_s, 0.0) <= 0.0 THEN 'insufficient_trend'
    WHEN a.floor_fault = 1 THEN 'coarse_floor'
    ELSE 'assessed'
  END AS assessment
FROM pick p
LEFT JOIN (
  SELECT
    equipment_id,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) AS fault_s,
    SUM(held_seconds) AS covered_s,
    MAX(CASE WHEN floor_fault = 1 AND held_seconds > 0.0 THEN 1 ELSE 0 END) AS floor_fault
  FROM final
  GROUP BY equipment_id
) a ON a.equipment_id = p.equipment_id;
