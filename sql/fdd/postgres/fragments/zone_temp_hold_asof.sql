-- Hold-then-not-assessable as-of for zone_air_temperature (ADR-015).
-- zt_bound is per equipment (0 = optional role not mapped). zt_known is per sample; 1 when not bound or within hold.
zt_equip AS (
  SELECT equipment_id,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN 1 ELSE 0 END) AS has_reading
  FROM history
  GROUP BY equipment_id
),
zt_obs AS (
  SELECT equipment_id, timestamp_utc, MAX(zone_air_temperature) AS zt_value
  FROM history
  WHERE zone_air_temperature IS NOT NULL
  GROUP BY equipment_id, timestamp_utc
),
zt_seen AS (
  SELECT
    equipment_id,
    timestamp_utc,
    MAX(CASE WHEN zone_air_temperature IS NOT NULL THEN timestamp_utc END) OVER (
      PARTITION BY equipment_id ORDER BY timestamp_utc ROWS UNBOUNDED PRECEDING
    ) AS zt_ts,
    MAX(zone_air_temperature) OVER (PARTITION BY equipment_id) AS zt_any
  FROM history
),
zt_asof AS (
  SELECT
    ms.equipment_id,
    ms.timestamp_utc,
    MAX(CASE WHEN ms.zt_any IS NULL THEN 1
             WHEN ms.zt_ts IS NOT NULL AND EXTRACT(EPOCH FROM (ms.timestamp_utc - ms.zt_ts)) <= {{MODE_HOLD_SECONDS}} THEN 1
             ELSE 0 END) AS zt_known,
    MAX(zo.zt_value) AS zone_air_temperature
  FROM zt_seen ms
  LEFT JOIN zt_obs zo ON zo.equipment_id = ms.equipment_id AND zo.timestamp_utc = ms.zt_ts
  GROUP BY ms.equipment_id, ms.timestamp_utc
)