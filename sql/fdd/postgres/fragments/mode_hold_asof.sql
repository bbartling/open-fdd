-- Hold-then-not-assessable as-of for operating_mode_status (#1922, ADR-015).
-- mode_known: 1 when the role is not bound, or the last sample is within MODE_HOLD_SECONDS; else 0 (unknown).
-- mode_on: carried mode above FAN_ON_MIN when known; when not bound defaults to on (fan-only gate).
mode_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(operating_mode_status) AS mode_value
  FROM history
  WHERE operating_mode_status IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
mode_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN operating_mode_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS mode_ts,
    MAX(operating_mode_status) OVER (PARTITION BY equipment_id) AS mode_any
  FROM history
),
mode_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1
             WHEN ms.mode_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.mode_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
             ELSE 0 END) AS mode_known,
    MAX(CASE WHEN ms.mode_any IS NULL THEN 1
             WHEN mo.mode_value > 0.05 THEN 1
             ELSE 0 END) AS mode_on
  FROM mode_seen ms
  LEFT JOIN mode_obs mo ON mo.equipment_id = ms.equipment_id AND mo.timestamp_utc = ms.mode_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
)
