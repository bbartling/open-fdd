-- SV-STALE expected series and windows ({{> sv_stale_expected}}).
eq_window AS (
  SELECT equipment_id, MIN(epoch_seconds) AS start_epoch, MAX(epoch_seconds) AS end_epoch
  FROM (
    SELECT equipment_id, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds FROM history
    UNION ALL
    SELECT equipment_id, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds FROM sensor_history
    WHERE sensor_role IN ({{ASSESSABLE_ROLES}})
  ) observed
  GROUP BY equipment_id
),
declared AS (
  SELECT equipment_id, series_id, MIN(sensor_role) AS sensor_role,
    MIN(EXTRACT(EPOCH FROM window_start)) AS start_epoch, MAX(EXTRACT(EPOCH FROM window_end)) AS end_epoch
  FROM sweep_series
  WHERE sensor_role IN ({{ASSESSABLE_ROLES}})
  GROUP BY equipment_id, series_id
),
observed_series AS (
  SELECT equipment_id, series_id, MIN(sensor_role) AS sensor_role
  FROM sensor_history
  WHERE sensor_role IN ({{ASSESSABLE_ROLES}})
  GROUP BY equipment_id, series_id
),
expected AS (
  SELECT equipment_id, series_id, sensor_role, start_epoch, end_epoch FROM declared
  UNION ALL
  SELECT o.equipment_id, o.series_id, o.sensor_role, w.start_epoch, w.end_epoch
  FROM observed_series o
  JOIN eq_window w ON w.equipment_id = o.equipment_id
  LEFT JOIN declared d ON d.equipment_id = o.equipment_id AND d.series_id = o.series_id
  WHERE d.series_id IS NULL
)
