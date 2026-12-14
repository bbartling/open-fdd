-- Hold-then-not-assessable as-of for occupancy_status (ADR-015).
-- occ_known follows MODE_HOLD_SECONDS. occ_unoccupied applies the portable unoccupied test to the carried value.
occ_equip AS (
  SELECT equipment_id,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) AS has_occupancy
  FROM history
  GROUP BY equipment_id
),
occ_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(occupancy_status) AS occ_value
  FROM history
  WHERE occupancy_status IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
occ_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS occ_ts,
    MAX(occupancy_status) OVER (PARTITION BY equipment_id) AS occ_any
  FROM history
),
occ_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE WHEN ms.occ_any IS NULL THEN 0
             WHEN ms.occ_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.occ_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
             ELSE 0 END) AS occ_known,
    MAX(CASE
      WHEN mo.occ_value IS NULL THEN 0
      WHEN LOWER(trim(CAST(mo.occ_value AS VARCHAR))) IN
           ('unoccupied','unocc','off','false','night','standby','setback','no')
      THEN 1
      WHEN fdd.try_double(trim(CAST(mo.occ_value AS VARCHAR))) IS NOT NULL
           AND fdd.try_double(trim(CAST(mo.occ_value AS VARCHAR))) <= 0.05
      THEN 1
      ELSE 0
    END) AS occ_unoccupied
  FROM occ_seen ms
  LEFT JOIN occ_obs mo ON mo.equipment_id = ms.equipment_id AND mo.timestamp_utc = ms.occ_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
)