-- Zone temperature + occupancy hold-asof for VAV-1 (shared history scan).
occ_equip AS (
  SELECT equipment_id,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN 1 ELSE 0 END) AS has_occupancy
  FROM history
  GROUP BY equipment_id
),
zt_equip AS (
  SELECT equipment_id,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END) AS has_reading
  FROM history
  GROUP BY equipment_id
),
hold_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN occupancy_status IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS occ_ts,
    MAX(occupancy_status) OVER (PARTITION BY equipment_id) AS occ_any,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS zt_ts,
    MAX(zone_air_temperature) OVER (PARTITION BY equipment_id) AS zt_any
  FROM history
),
occ_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(occupancy_status) AS occ_value
  FROM history
  WHERE occupancy_status IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
zt_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(zone_air_temperature) AS zt_value
  FROM history
  WHERE zone_air_temperature IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
occ_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE
      WHEN ms.occ_any IS NULL THEN 0
      WHEN ms.occ_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.occ_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
      ELSE 0
    END) AS occ_known,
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
  FROM hold_seen ms
  LEFT JOIN occ_obs mo ON mo.equipment_id = ms.equipment_id AND mo.timestamp_utc = ms.occ_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
),
zt_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE
      WHEN ms.zt_any IS NULL THEN 0
      WHEN ms.zt_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.zt_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
      ELSE 0
    END) AS zt_known,
    MAX(zo.zt_value) AS zone_air_temperature
  FROM hold_seen ms
  LEFT JOIN zt_obs zo ON zo.equipment_id = ms.equipment_id AND zo.timestamp_utc = ms.zt_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
)
