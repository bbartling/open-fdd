-- SV-STALE gap intervals through scored aggregates ({{> sv_stale_intervals}}). Requires prior expected CTE.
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
),
final AS (
  SELECT equipment_id, series_id, sensor_role, epoch_seconds AS segment_epoch, 0 AS confirmed,
    CASE WHEN dt_seconds > {{STALE_AFTER_SECONDS}} THEN {{STALE_AFTER_SECONDS}} ELSE dt_seconds END AS held_seconds
  FROM intervals
  UNION ALL
  SELECT equipment_id, series_id, sensor_role, epoch_seconds + {{STALE_AFTER_SECONDS}} AS segment_epoch, 1 AS confirmed,
    dt_seconds - {{STALE_AFTER_SECONDS}} AS held_seconds
  FROM intervals
  WHERE dt_seconds > {{STALE_AFTER_SECONDS}}
),
scored AS (
  SELECT equipment_id, series_id, sensor_role,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours
  FROM final
  GROUP BY equipment_id, series_id, sensor_role
)
