-- PID-HUNT OR across control outputs per timestamp ({{> pid_any_output_by_time}}).
base AS (
  SELECT
    po.equipment_id,
    po.timestamp_utc,
    MAX(po.raw_fault) AS raw_fault,
    MAX(po.mode_known) AS mode_known,
    CASE
      WHEN MAX(COALESCE(hb.fan_on, 0)) = 0 THEN 0
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(MAX(hist.operating_status), 0) <= 0.05 THEN 0
      WHEN MAX(COALESCE(hb.fan_on, 0)) = 1 THEN 1
      ELSE 0
    END AS proof_active
  FROM per_out po
  LEFT JOIN history hist USING (equipment_id, timestamp_utc)
  LEFT JOIN hb ON hb.equipment_id = po.equipment_id AND hb.timestamp_utc = po.timestamp_utc
  GROUP BY po.equipment_id, po.timestamp_utc
)
