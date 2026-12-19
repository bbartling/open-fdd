-- SV-STALE window and gap intervals ({{> textbook_sv_stale_plumbing}}).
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
),
sweep_mask AS (
  SELECT sensor_role, unit, MAX(CASE WHEN fdd.sweep_assessable_sql_role(sensor_role, unit) THEN 1 ELSE 0 END) = 1 AS assessable
  FROM (SELECT DISTINCT sensor_role, unit FROM sensor_history) pairs
  GROUP BY sensor_role, unit
),
points AS (
  SELECT e.equipment_id, e.series_id, e.sensor_role, EXTRACT(EPOCH FROM s.timestamp_utc) AS epoch_seconds
  FROM expected e
  JOIN sensor_history s ON s.equipment_id = e.equipment_id AND s.series_id = e.series_id
  LEFT JOIN sweep_mask m
    ON m.sensor_role IS NOT DISTINCT FROM s.sensor_role AND m.unit IS NOT DISTINCT FROM s.unit
  WHERE s.value IS NOT NULL AND m.assessable
    AND EXTRACT(EPOCH FROM s.timestamp_utc) >= e.start_epoch
    AND EXTRACT(EPOCH FROM s.timestamp_utc) <= e.end_epoch
  UNION ALL
  SELECT equipment_id, series_id, sensor_role, start_epoch AS epoch_seconds FROM expected
  UNION ALL
  SELECT equipment_id, series_id, sensor_role, end_epoch AS epoch_seconds FROM expected
),
steps AS (
  SELECT points.*,
    LEAD(epoch_seconds) OVER (PARTITION BY equipment_id, series_id ORDER BY epoch_seconds) AS next_epoch
  FROM points
),
intervals AS (
  SELECT equipment_id, series_id, sensor_role, epoch_seconds, next_epoch - epoch_seconds AS dt_seconds
  FROM steps
  WHERE next_epoch IS NOT NULL AND next_epoch > epoch_seconds
)
