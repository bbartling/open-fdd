-- PID-HUNT OR across control outputs per timestamp ({{> pid_any_output_by_time}}).
base AS (
  SELECT
    po.equipment_id,
    po.timestamp_utc,
    MAX(po.raw_fault) AS raw_fault,
    MAX(po.mode_known) AS mode_known,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN MAX(history.operating_status) > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM per_out po
  LEFT JOIN history ON history.equipment_id = po.equipment_id AND history.timestamp_utc = po.timestamp_utc
  GROUP BY po.equipment_id, po.timestamp_utc
)
